"""Adapter for the Pandora simplified VLM generation contract (G8.6)."""
import codecs
import ctypes as C
import json
import os
import sys
from pathlib import Path

from types import MappingProxyType
from ._cache import _CacheInfo

from ._generation import (
    ALL_GENERATION_PARAMETERS,
    GenerationModelMixin,
    GenerationCapabilities,
    GenerationStream,
    GenerationUpdate,
    VideoPreprocessResult,
    prepare_request,
    InputError,
    UnsupportedFeatureError,
    BusyError,
    ClosedError,
    InferenceError,
    _remember_cache_cleanup_error,
)


def _freeze(obj):
    if isinstance(obj, dict):
        return MappingProxyType({k: _freeze(v) for k, v in obj.items()})
    if isinstance(obj, list):
        return tuple(_freeze(v) for v in obj)
    return obj


def install_vlm_api(engine_class, native_error, would_block):
    class VLMModel(GenerationModelMixin, engine_class):
        def __init__(
            self,
            model_dir=None,
            *,
            library=None,
            protect_process=False,
            max_output_tokens=256,
            max_output_words=60,
            max_concurrency=1,
            async_init=False,
            video_decode_workers=None,
            **options,
        ):
            if type(async_init) is not bool:
                raise InputError('async_init must be a bool', operation='from_pretrained')
            if type(max_concurrency) is not int or not 1 <= max_concurrency <= 64:
                raise InputError('max_concurrency must be a positive integer in [1, 64]', operation='from_pretrained')
            try:
                super().__init__(
                    model_dir,
                    library=library,
                    protect_process=protect_process,
                    max_output_tokens=max_output_tokens,
                    max_output_words=max_output_words,
                    max_concurrency=max_concurrency,
                    async_init=async_init,
                    video_decode_workers=video_decode_workers,
                    **options,
                )
                fn = self._lib.mage_vl_configure_request
                fn.argtypes, fn.restype = [C.c_void_p, C.c_char_p], C.c_int32
                fn = self._lib.mage_vl_start_image_rgb
                fn.argtypes, fn.restype = [C.c_void_p, C.c_void_p, C.c_size_t], C.c_int32
                fn_wh = getattr(self._lib, 'mage_vl_start_image_rgb_wh', None)
                if fn_wh is not None:
                    fn_wh.argtypes = [C.c_void_p, C.c_void_p, C.c_size_t, C.c_int32, C.c_int32]
                    fn_wh.restype = C.c_int32
                fn_sub_wh = getattr(self._lib, 'mage_vl_request_submit_image_rgb_wh', None)
                if fn_sub_wh is not None:
                    fn_sub_wh.argtypes = [
                        C.c_void_p, C.c_uint64, C.c_char_p, C.c_void_p, C.c_size_t,
                        C.c_int32, C.c_int32, C.POINTER(C.c_void_p),
                    ]
                    fn_sub_wh.restype = C.c_int32
                self._vision_multishape = bool(self.query_config().get('vision_multishape', False))
                self._cache_owner = None
                self._live_caches = set()
                for name, args in (
                    ('mage_vl_start_text', [C.c_void_p]),
                    ('mage_vl_cache_begin', [C.c_void_p, C.POINTER(C.c_uint64)]),
                    ('mage_vl_cache_release', [C.c_void_p, C.c_uint64]),
                    ('mage_vl_cache_reset', [C.c_void_p, C.c_uint64]),
                    ('mage_vl_cache_get_info', [C.c_void_p, C.c_uint64, C.POINTER(_CacheInfo)]),
                    ('mage_vl_configure_cached_request', [C.c_void_p, C.c_uint64, C.c_char_p]),
                ):
                    fn = getattr(self._lib, name)
                    fn.argtypes = args
                    fn.restype = C.c_int32
                fn = self._lib.mage_vl_get_default_max_new_tokens
                fn.argtypes, fn.restype = [C.c_void_p, C.POINTER(C.c_uint32)], C.c_int32
                default_max_tokens = C.c_uint32()
                self._check(fn(self._handle, C.byref(default_max_tokens)))
                self._initialize_generation(
                    GenerationCapabilities(
                        ("image", "video"),
                        ("system", "user", "assistant"),
                        True,
                        ALL_GENERATION_PARAMETERS,
                        max_concurrent_requests=max_concurrency,
                        max_instances_per_process=1,
                        max_concurrency=max_concurrency,
                        async_init=async_init,
                        cache_reset=True,
                        cache_query=True,
                    ),
                    {
                        "max_new_tokens": default_max_tokens.value,
                        "do_sample": False,
                        "temperature": 1.0,
                        "top_p": 1.0,
                        "top_k": 0,
                        "repetition_penalty": 1.0,
                        "presence_penalty": 0.0,
                        "frequency_penalty": 0.0,
                        "seed": None,
                    },
                )
            except BaseException as exc:
                if getattr(self, '_handle', None):
                    engine_class.close(self)
                if isinstance(exc, native_error):
                    raise self._native_error(exc, 'from_pretrained') from exc
                if isinstance(exc, AttributeError):
                    raise UnsupportedFeatureError(
                        'VLMModel requires a matching native library with the generation API',
                        operation='from_pretrained',
                    ) from exc
                if isinstance(exc, OSError):
                    raise InferenceError(str(exc), operation='from_pretrained') from exc
                raise

        @property
        def handle(self):
            self._check_pid()
            return self._handle

        def _native_error(self, error, operation):
            code = error.status
            if code in (-1, -9):
                return InputError(str(error), native_code=code, operation=operation)
            if code == -8:
                return UnsupportedFeatureError(str(error), native_code=code, operation=operation)
            if code == -10:
                return BusyError(str(error), native_code=code, operation=operation)
            if code == -11:
                return InferenceError(str(error), native_code=code, operation=operation, category='authorization')
            if code == -2:
                return InferenceError(str(error), native_code=code, operation=operation, category='resource')
            if code == -6:
                return InferenceError(str(error), native_code=code, operation=operation, category='internal')
            return InferenceError(str(error), native_code=code, operation=operation, category='backend')

        def _validate_request(self, request):
            maximum = request.get('max_new_tokens', self.generation_config['max_new_tokens'])
            if maximum >= self.info()['context_tokens'] - 1:
                raise InputError('max_new_tokens exceeds model context')

        def _consume_c_json(self, ptr):
            try:
                if not ptr.value:
                    return {}
                return json.loads(C.string_at(ptr.value).decode('utf-8'))
            finally:
                if ptr.value:
                    self._lib.mage_vl_free_string(ptr)

        def inspect_video(self, path):
            self._check_pid()
            if not self.handle:
                raise ClosedError('Model is closed')
            fn = getattr(self._lib, 'mage_vl_inspect_video', None)
            if fn is None:
                raise UnsupportedFeatureError('Loaded native library does not support inspect_video')
            out = C.c_void_p()
            try:
                rc = fn(self._handle, os.fsencode(os.fspath(path)), C.byref(out))
                self._check(rc)
                return self._consume_c_json(out)
            except native_error as exc:
                if out.value:
                    self._lib.mage_vl_free_string(out)
                raise self._native_error(exc, 'inspect_video') from exc

        def preprocess_video(self, path, *, video_options=None, include_frames=False):
            self._check_pid()
            if not self.handle:
                raise ClosedError('Model is closed')
            if type(include_frames) is not bool:
                raise InputError('include_frames must be a bool')
            fn = getattr(self._lib, 'mage_vl_preprocess_video', None)
            if fn is None:
                raise UnsupportedFeatureError('Loaded native library does not support preprocess_video')
            vopt_bytes = json.dumps(dict(video_options)).encode('utf-8') if video_options is not None else None
            meta_ptr = C.c_void_p()
            rgb_ptr = C.c_void_p()
            rgb_bytes = C.c_size_t(0)
            try:
                rc = fn(
                    self._handle,
                    os.fsencode(os.fspath(path)),
                    vopt_bytes,
                    1 if include_frames else 0,
                    C.byref(meta_ptr),
                    C.byref(rgb_ptr),
                    C.byref(rgb_bytes),
                )
                self._check(rc)
                data = self._consume_c_json(meta_ptr)
                frames = None
                if include_frames:
                    import numpy as np
                    w = int(data['width'])
                    h = int(data['height'])
                    n = int(data['frame_count'])
                    if rgb_ptr.value and rgb_bytes.value > 0:
                        raw = C.string_at(rgb_ptr.value, rgb_bytes.value)
                        arr = np.frombuffer(raw, dtype=np.uint8).reshape((n, h, w, 3)).copy()
                        frames = tuple(arr[i] for i in range(n))
                    else:
                        frames = ()
                return VideoPreprocessResult(
                    mode=str(data.get('mode', 'codec')),
                    metadata=_freeze(data.get('metadata', {})),
                    applied_options=_freeze(data.get('applied_options', {})),
                    frame_indices=tuple(int(i) for i in data.get('frame_indices', ())),
                    frame_timestamps_s=tuple(float(t) for t in data.get('frame_timestamps_s', ())),
                    frame_count=int(data.get('frame_count', 0)),
                    width=int(data.get('width', 512)),
                    height=int(data.get('height', 288)),
                    visual_units=int(data.get('visual_units', 0)),
                    estimated_video_tokens=int(data.get('estimated_video_tokens', 0)),
                    statistics=_freeze(data.get('statistics', {})),
                    frames=frames,
                )
            except native_error as exc:
                if meta_ptr.value:
                    self._lib.mage_vl_free_string(meta_ptr)
                raise self._native_error(exc, 'preprocess_video') from exc
            finally:
                if rgb_ptr.value:
                    self._lib.mage_vl_free_buffer(rgb_ptr)

        def count_tokens(self, copied_messages, *, visual=None, visual_text=None,
                         video_options=None, past_key_values=None, max_new_tokens=None):
            self._check_pid()
            if not self.handle:
                raise ClosedError('Model is closed')
            fn = getattr(self._lib, 'mage_vl_count_tokens', None)
            if fn is None:
                raise UnsupportedFeatureError('Loaded native library does not support count_tokens')
            if past_key_values is not None:
                past_key_values._check(self)
            cache_id = past_key_values._id if (past_key_values is not None and past_key_values._id) else 0
            payload = {
                'messages': [dict(m) for m in copied_messages],
                'input_kind': visual[0] if visual is not None else 'text',
            }
            if visual_text is not None:
                payload['visual_prefix_text'] = visual_text[0]
                payload['messages'][-1]['content'] = visual_text[1]
            if max_new_tokens is not None:
                if isinstance(max_new_tokens, bool) or not isinstance(max_new_tokens, int) or max_new_tokens < 1:
                    raise InputError('max_new_tokens must be a positive integer')
                payload['max_new_tokens'] = max_new_tokens
            video_path = os.fsencode(os.fspath(visual[1])) if (visual is not None and visual[0] == 'video') else None
            vopt_bytes = json.dumps(dict(video_options)).encode('utf-8') if video_options is not None else None
            out = C.c_void_p()
            try:
                rc = fn(
                    self._handle,
                    cache_id,
                    json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                    video_path,
                    vopt_bytes,
                    C.byref(out),
                )
                self._check(rc)
                plan = self._consume_c_json(out)
                if isinstance(plan, dict):
                    plan.setdefault('input_tokens', plan.get('total_tokens', plan.get('prompt_tokens', 0)))
                    plan.setdefault('new_prefill_tokens', plan.get('prompt_tokens', 0))
                    plan.setdefault('reserved_output_tokens', max_new_tokens or 0)
                return plan
            except native_error as exc:
                if out.value:
                    self._lib.mage_vl_free_string(out)
                raise self._native_error(exc, 'count_tokens') from exc

        def generate_stream(
            self,
            prompt=None,
            *,
            messages=None,
            images=None,
            videos=None,
            max_new_tokens=None,
            do_sample=None,
            temperature=None,
            top_p=None,
            top_k=None,
            repetition_penalty=None,
            presence_penalty=None,
            frequency_penalty=None,
            seed=None,
            _visual_text=None,
            _cache=None,
            video_options=None,
            video_target_canvas=None,
            video_group_size=None,
            video_images_per_group=None,
        ):
            self._check_pid()
            is_concurrent = self._max_concurrency > 1
            with self._request_lock:
                if not self.handle:
                    raise ClosedError('Model is closed')
                if self._failed:
                    raise InferenceError('Model failed; close and recreate it')
                if not is_concurrent:
                    if self._active is not None:
                        raise BusyError('Close the active request before starting another')
                    if self._cache_owner is not None and self._cache_owner is not _cache:
                        raise BusyError('A cache conversation owns this model; close its cache first')
                if _cache is not None:
                    _cache._check(self)
                if images is not None and videos is not None:
                    raise InputError('Provide only one visual input')
                request = prepare_request(
                    prompt,
                    messages,
                    dict(
                        max_new_tokens=max_new_tokens,
                        do_sample=do_sample,
                        temperature=temperature,
                        top_p=top_p,
                        top_k=top_k,
                        repetition_penalty=repetition_penalty,
                        presence_penalty=presence_penalty,
                        frequency_penalty=frequency_penalty,
                        seed=seed,
                    ),
                    self.capabilities.generation_parameters,
                )
                if _visual_text is not None:
                    request['visual_prefix_text'] = _visual_text[0]
                    request['messages'][-1]['content'] = _visual_text[1]
                self._validate_request(request)
                if _cache is not None and _cache._id and _cache._native_status()['turns']:
                    if len(request['messages']) != 1 or request['messages'][0]['role'] != 'user':
                        raise UnsupportedFeatureError('Cached follow-ups accept one new user message')
                has_legacy_video = any(
                    v is not None for v in (video_target_canvas, video_group_size, video_images_per_group)
                )
                if videos is None and has_legacy_video:
                    raise InputError('Video codec parameters require a new video in this request')
                request['input_kind'] = 'image' if images is not None else 'video' if videos is not None else 'text'
                if images is not None:
                    from ._image import read_image_canvas
                    img_rgb, img_w, img_h = read_image_canvas(images, multishape=self._vision_multishape)
                    request['_image'] = img_rgb
                    request['_image_wh'] = (img_w, img_h)
                elif videos is not None:
                    if not isinstance(videos, (str, os.PathLike)):
                        raise InputError('videos must name one local file')
                    path = Path(videos).expanduser()
                    if not path.is_file():
                        raise InputError(f'Video not found: {path}')
                    vopt = dict(video_options) if video_options is not None else {}
                    if video_target_canvas is not None:
                        vopt.setdefault('target_canvases', video_target_canvas)
                    if video_group_size is not None:
                        vopt.setdefault('group_size', video_group_size)
                    if video_images_per_group is not None:
                        vopt.setdefault('images_per_group', video_images_per_group)
                    request['_video_path'] = str(path)
                    if vopt:
                        request['_video_options'] = vopt
                if _cache is not None:
                    request['_cache'] = _cache
                stream = GenerationStream(self, request)
                if _cache is not None:
                    _cache._bind(self)
                    self._live_caches.add(_cache)
                    if not is_concurrent:
                        self._cache_owner = _cache
                if not is_concurrent:
                    self._active = stream
                self._active_streams.add(stream)
                return stream

        def generate(
            self,
            prompt=None,
            *,
            messages=None,
            images=None,
            videos=None,
            max_new_tokens=None,
            do_sample=None,
            temperature=None,
            top_p=None,
            top_k=None,
            repetition_penalty=None,
            presence_penalty=None,
            frequency_penalty=None,
            seed=None,
            video_options=None,
        ):
            with self.generate_stream(
                prompt,
                messages=messages,
                images=images,
                videos=videos,
                max_new_tokens=max_new_tokens,
                do_sample=do_sample,
                temperature=temperature,
                top_p=top_p,
                top_k=top_k,
                repetition_penalty=repetition_penalty,
                presence_penalty=presence_penalty,
                frequency_penalty=frequency_penalty,
                seed=seed,
                video_options=video_options,
            ) as stream:
                for _ in stream:
                    pass
                return stream.result

        def _iterate(self, request, cancel):
            if getattr(self._lib, 'mage_vl_request_submit_video', None) is not None:
                yield from self._iterate_concurrent(request, cancel)
                return
            if self._max_concurrency > 1:
                yield from self._iterate_concurrent(request, cancel)
                return
            yield from self._iterate_k1(request, cancel)

        def _iterate_concurrent(self, request, cancel):
            payload = {k: v for k, v in request.items() if not k.startswith('_')}
            decoder = codecs.getincrementaldecoder('utf-8')('strict')
            cache = request.get('_cache')
            req_handle = C.c_void_p()
            text, terminal = '', None
            success = False
            preserve_input_error = False
            stats = MappingProxyType({})
            try:
                raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
                cache_id = 0
                if cache is not None:
                    cache._begin_native()
                    cache_id = cache._id
                if request['input_kind'] == 'text':
                    rc = self._lib.mage_vl_request_submit_text(
                        self._handle, cache_id, raw, C.byref(req_handle)
                    )
                elif request['input_kind'] == 'video':
                    vpath = os.fsencode(request['_video_path'])
                    vopt = request.get('_video_options')
                    vopt_bytes = json.dumps(vopt).encode('utf-8') if vopt else None
                    rc = self._lib.mage_vl_request_submit_video(
                        self._handle, cache_id, raw, vpath, vopt_bytes, C.byref(req_handle)
                    )
                else:
                    image = request['_image']
                    img_w, img_h = request.get('_image_wh', (512, 288))
                    buf = C.create_string_buffer(image)
                    fn_sub_wh = getattr(self._lib, 'mage_vl_request_submit_image_rgb_wh', None)
                    if fn_sub_wh is not None:
                        rc = fn_sub_wh(
                            self._handle, cache_id, raw, buf, len(image), img_w, img_h, C.byref(req_handle)
                        )
                    else:
                        rc = self._lib.mage_vl_request_submit_image_rgb(
                            self._handle, cache_id, raw, buf, len(image), C.byref(req_handle)
                        )
                self._check(rc)

                out_buf = (C.c_uint8 * 4096)()
                got = C.c_size_t()
                stop = C.c_uint32()
                cancelling = False
                while terminal is None:
                    if cancel.is_set() and not cancelling:
                        self._lib.mage_vl_request_cancel(req_handle)
                        cancelling = True
                    rc = self._lib.mage_vl_request_poll(
                        req_handle, out_buf, 4096, C.byref(got), C.byref(stop), 50
                    )
                    if rc < 0:
                        msg = self._lib.mage_vl_request_last_error(req_handle)
                        raise native_error(rc, (msg or b'Concurrent request failed').decode('utf-8', 'replace'))
                    if got.value > 0:
                        delta = decoder.decode(bytes(out_buf[: got.value]))
                        if delta:
                            text += delta
                            yield GenerationUpdate(text, delta)
                    if stop.value != 0:
                        terminal = int(stop.value)
                tail = decoder.decode(b'', final=True)
                if tail:
                    text += tail
                    yield GenerationUpdate(text, tail)
                reason = {1: 'stop', 2: 'length', 4: 'cancelled'}.get(terminal)
                if reason is None:
                    raise InferenceError('Runtime did not provide a supported terminal reason')
                stats_fn = getattr(self._lib, 'mage_vl_request_stats', None)
                if stats_fn is not None:
                    s_ptr = C.c_void_p()
                    if stats_fn(req_handle, C.byref(s_ptr)) == 0 and s_ptr.value:
                        raw_stats = self._consume_c_json(s_ptr)
                        if isinstance(raw_stats, dict):
                            raw_stats.setdefault('cached_tokens', 0)
                            if 'context_tokens' not in raw_stats and 'prompt_tokens' in raw_stats:
                                raw_stats['context_tokens'] = int(raw_stats['cached_tokens']) + int(raw_stats['prompt_tokens'])
                        stats = _freeze(raw_stats)
                success = reason == 'stop'
                yield GenerationUpdate(text, '', reason, statistics=stats)
            except native_error as exc:
                error = self._native_error(exc, 'generate')
                if isinstance(error, (InputError, UnsupportedFeatureError, BusyError)) and not req_handle.value:
                    preserve_input_error = True
                raise error from exc
            except UnicodeError as exc:
                raise InferenceError('Invalid UTF-8 from native generation', operation='decode') from exc
            finally:
                if req_handle.value:
                    self._lib.mage_vl_request_destroy(req_handle)
                    req_handle = C.c_void_p()
                if cache is not None:
                    if not success and not preserve_input_error:
                        cache._invalidate()
                    request['_cache_cleanup_done'] = True

        def _iterate_k1(self, request, cancel):
            source = request.get('_source')
            payload = {k: v for k, v in request.items() if not k.startswith('_')}
            decoder = codecs.getincrementaldecoder('utf-8')('strict')
            text, terminal, cursor = '', None, 0
            started = cancelling = False
            cache = request.get('_cache')
            success = False
            entered_execution = False
            preserve_input_error = False
            try:
                raw = json.dumps(payload, ensure_ascii=False).encode()
                if cache is None:
                    self.reset()
                    self._check(self._lib.mage_vl_configure_request(self._handle, raw))
                else:
                    cache._begin_native()
                    self._check(self._lib.mage_vl_configure_cached_request(self._handle, cache._id, raw))
                if request['input_kind'] == 'text':
                    self._check(self._lib.mage_vl_start_text(self._handle))
                elif source is None:
                    image = request['_image']
                    img_w, img_h = request.get('_image_wh', (512, 288))
                    buffer = C.create_string_buffer(image)
                    fn_wh = getattr(self._lib, 'mage_vl_start_image_rgb_wh', None)
                    if fn_wh is not None:
                        self._check(fn_wh(self._handle, buffer, len(image), img_w, img_h))
                    else:
                        self._check(self._lib.mage_vl_start_image_rgb(self._handle, buffer, len(image)))
                else:
                    self.open_stream(source.metadata, source.extradata, source.keyframes)
                    self.enqueue(
                        0,
                        0,
                        source.metadata['frame_count'],
                        request['messages'][-1]['content'],
                        group_frames=1,
                        sampled_frames_per_group=request['video_codec']['group_size'],
                        canvases_per_group=request['video_codec']['images_per_group'],
                    )
                started = True
                if cache is not None:
                    request['_cache_abort_pending'] = True
                eof = False
                while terminal is None:
                    if cancel.is_set() and not cancelling:
                        try:
                            self.abort(0)
                        except BaseException as exc:
                            if cache is not None:
                                _remember_cache_cleanup_error(request, None, exc)
                            raise
                        request.pop('_cache_abort_pending', None)
                        cancelling = True
                    if not cancelling and source is not None and cursor < len(source.packets):
                        packet = source.packets[cursor]
                        try:
                            self.feed(packet.data, packet.pts, packet.dts, packet.duration, packet.flags)
                            cursor += 1
                        except would_block:
                            pass
                    elif not cancelling and source is not None and not eof:
                        self.finish_input()
                        eof = True
                    try:
                        entered_execution = True
                        self.next()
                    except would_block:
                        pass
                    delta_parts = []
                    while True:
                        item = self.read_text()
                        if item is None:
                            break
                        segment, raw_chunk = item
                        if segment != 0:
                            raise InferenceError('Output belongs to a different request')
                        delta = decoder.decode(raw_chunk)
                        if delta:
                            delta_parts.append(delta)
                    while True:
                        event = self.read_event()
                        if event is None:
                            break
                        if event['type'] in (3, 4):
                            terminal = event['stop_reason']
                            request.pop('_cache_abort_pending', None)
                    if delta_parts:
                        delta = ''.join(delta_parts)
                        text += delta
                        yield GenerationUpdate(text, delta)
                tail = decoder.decode(b'', final=True)
                if tail:
                    text += tail
                    yield GenerationUpdate(text, tail)
                reason = {1: 'stop', 2: 'length', 4: 'cancelled'}.get(terminal)
                if reason is None:
                    raise InferenceError('Runtime did not provide a supported terminal reason')
                success = reason == 'stop'
                yield GenerationUpdate(text, '', reason)
            except native_error as exc:
                error = self._native_error(exc, 'generate')
                preserve_input_error = isinstance(error, InputError) and not entered_execution
                if isinstance(error, InputError) and cache is not None:
                    state = cache._native_status()
                    preserve_input_error = bool(
                        state['valid'] and state['backend_tokens'] == state['cached_tokens']
                    )
                if isinstance(error, InferenceError):
                    self._failed = True
                raise error from exc
            except UnicodeError as exc:
                self._failed = True
                raise InferenceError('Invalid UTF-8 from native generation', operation='decode') from exc
            finally:
                if cache is not None:
                    original = sys.exc_info()[1]
                    try:
                        if not success and not preserve_input_error:
                            self._cleanup_cached_request(request)
                        request['_cache_cleanup_done'] = True
                    except BaseException as exc:
                        if original is None or isinstance(original, GeneratorExit):
                            if isinstance(exc, native_error):
                                raise self._native_error(exc, 'request_cleanup') from exc
                            raise
                        _remember_cache_cleanup_error(request, original, exc)
                elif started:
                    try:
                        self.reset()
                    except native_error as exc:
                        self._failed = True
                        raise self._native_error(exc, 'request_cleanup') from exc

        def _cleanup_cached_request(self, request):
            cache = request['_cache']
            cache._invalid = True
            if self._max_concurrency == 1 and request.get('_cache_abort_pending'):
                try:
                    self.abort(0)
                except native_error as exc:
                    if exc.status != -5 or self.info()['generation_active']:
                        raise
                request.pop('_cache_abort_pending', None)
            cache._invalidate()

        def _on_stream_close(self, request):
            cache = request.get('_cache') if request else None
            if cache is not None:
                try:
                    if not request.get('_cache_cleanup_done'):
                        self._cleanup_cached_request(request)
                        request['_cache_cleanup_done'] = True
                finally:
                    cache._busy = False

        def close(self):
            self._check_pid()
            lock = getattr(self, '_request_lock', None)
            if lock is None:
                return engine_class.close(self)
            with lock:
                live_caches = list(getattr(self, '_live_caches', ()))
                cache = self._cache_owner
                if cache is not None and cache not in live_caches:
                    live_caches.append(cache)
                release_failed = any(c._release_failed for c in live_caches)
                active_streams = getattr(self, '_active_streams', set())
                if (self._active is not None or active_streams) and not (
                    release_failed and self._active is not None and self._active._cleanup_failed
                ):
                    raise BusyError('Close the active LM stream before model.close()')
                for c in live_caches:
                    if c._id and self._handle:
                        try:
                            self._lib.mage_vl_cache_release(self._handle, c._id)
                        except BaseException:
                            pass
                    c._invalid = True
                    c._id = 0
                    c._owner = None
                    c._last.update(valid=False, backend_tokens=0)
                    c._busy = False
                self._live_caches.clear()
                self._cache_owner = None
                try:
                    engine_class.close(self)
                finally:
                    if not self._handle:
                        self._active = None
                        self._active_streams.clear()

    VLMModel.__name__ = 'VLMModel'
    VLMModel.__qualname__ = 'VLMModel'
    VLMModel.__module__ = 'mage_vl'
    return VLMModel
