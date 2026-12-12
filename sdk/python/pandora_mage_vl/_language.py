"""LM v1/v2 application entry (G8.6); model inference remains in the shared native SDK."""
from collections.abc import Mapping
import os
from pathlib import Path
from ._engine import VLMModel as _VLMModel, Engine as _PacketEngine
from ._generation import ALL_GENERATION_PARAMETERS, InputError, UnsupportedFeatureError
from ._cache import DynamicCache


class Capabilities(dict):
    """Read-only capabilities mapping supporting both dict['key'] and attribute .key access."""

    def __init__(self, *, max_concurrency=1, async_init=False, context_capacity=4096,
                 video_preprocessing=None, video_decode_workers=2):
        vp = video_preprocessing or {
            'mode': 'codec',
            'modes': ('codec',),
            'inspect_video': True,
            'preprocess_video': True,
            'supported_options': (
                'mode', 'target_canvases', 'group_size', 'images_per_group',
                'start_s', 'end_s', 'max_bytes',
            ),
            'defaults': {
                'mode': 'codec',
                'target_canvases': 12,
                'group_size': 20,
                'images_per_group': 4,
                'start_s': None,
                'end_s': None,
                'max_bytes': 268435456,
            },
            'canvas_resolution': (512, 288),
            'tokens_per_canvas': 144,
            'max_canvases': 24,
            'max_bytes': 268435456,
            'parallel_decoders': True,
        }
        super().__init__(
            {
                'model_id': 'mage-vl',
                'inputs': ('text', 'image', 'video'),
                'outputs': ('text',),
                'input_types': ('text', 'image', 'video'),
                'output_types': ('text',),
                'streaming': True,
                'multi_turn': True,
                'generation_parameters': ALL_GENERATION_PARAMETERS,
                'text_only': True,
                'max_media_per_request': 1,
                'max_video_per_message': 1,
                'cross_turn_cache': True,
                'cache_seed_history': True,
                'cache_query': True,
                'cache_reset': True,
                'cache_snapshot': True,
                'token_count': True,
                'generation_statistics': True,
                'cache_integration_status': (
                    'native_multi_conversation' if max_concurrency > 1 else 'native_single_conversation'
                ),
                'cached_followup_media': True,
                'video_parameters': (
                    'video_target_canvas',
                    'video_group_size',
                    'video_images_per_group',
                ),
                'video_preprocessing': vp,
                'video_decode_workers': int(video_decode_workers),
                'max_concurrency': int(max_concurrency),
                'max_concurrent_requests': int(max_concurrency),
                'max_instances_per_process': 1,
                'async_init': bool(async_init),
                'context_capacity': int(context_capacity),
                'context_usable_tokens': int(context_capacity),
                'default_system_prompt': 'You are a helpful assistant.',
            }
        )

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def _readonly(self, *args, **kwargs):
        raise TypeError('Capabilities is read-only')

    def __setitem__(self, *args, **kwargs):
        self._readonly(*args, **kwargs)

    def __delitem__(self, *args, **kwargs):
        self._readonly(*args, **kwargs)

    def clear(self, *args, **kwargs):
        self._readonly(*args, **kwargs)

    def pop(self, *args, **kwargs):
        self._readonly(*args, **kwargs)

    def popitem(self, *args, **kwargs):
        self._readonly(*args, **kwargs)

    def setdefault(self, *args, **kwargs):
        self._readonly(*args, **kwargs)

    def update(self, *args, **kwargs):
        self._readonly(*args, **kwargs)

    def __setattr__(self, name, value):
        raise TypeError('Capabilities is read-only')

    def __delattr__(self, name):
        raise TypeError('Capabilities is read-only')


def _adapt_messages(messages):
    if not isinstance(messages, (list, tuple)) or not messages:
        raise InputError('messages must be a nonempty sequence')
    copied = []
    media = None
    item_video_options = None
    before, after = '', ''
    for index, message in enumerate(messages):
        if not isinstance(message, Mapping) or set(message) != {'role', 'content'}:
            raise InputError('Each message requires role and content')
        role, content = message['role'], message['content']
        if isinstance(content, str):
            text = content
        elif isinstance(content, (list, tuple)) and content:
            pieces = []
            seen = False
            for item in content:
                if not isinstance(item, Mapping) or 'type' not in item:
                    raise InputError('Each content item requires type and its matching field')
                kind = item['type']
                if kind not in ('text', 'image', 'video', 'audio'):
                    raise UnsupportedFeatureError('Unsupported content type')
                allowed_keys = {'type', kind}
                if kind == 'video':
                    allowed_keys = {'type', 'video', 'video_options'}
                if not ({'type', kind} <= set(item) <= allowed_keys):
                    raise InputError('Content items require only type and its matching field')
                value = item[kind]
                if kind == 'text':
                    if not isinstance(value, str):
                        raise InputError('Text content must be a string')
                    pieces.append(value)
                    if index == len(messages) - 1:
                        if seen:
                            after += value
                        else:
                            before += value
                else:
                    if kind == 'audio':
                        raise UnsupportedFeatureError('This SDK build has no audio input adapter')
                    if role != 'user' or index != len(messages) - 1:
                        raise UnsupportedFeatureError('Media history is not yet supported by this SDK adapter')
                    if media is not None:
                        raise UnsupportedFeatureError('This SDK adapter accepts one visual file per request')
                    try:
                        path = os.fspath(value)
                        if not isinstance(path, str) or not path.strip() or '\0' in path:
                            raise ValueError('Empty or invalid media path')
                        value = Path(path).expanduser()
                        if not value.is_file():
                            raise ValueError('Media path must name a local file')
                    except (OSError, RuntimeError, TypeError, ValueError) as exc:
                        raise InputError(f'Invalid {kind} path') from exc
                    if kind == 'video' and 'video_options' in item and item['video_options'] is not None:
                        if not isinstance(item['video_options'], Mapping):
                            raise InputError('video_options must be a mapping')
                        item_video_options = dict(item['video_options'])
                    media = (kind, value)
                    seen = True
            text = ''.join(pieces)
        else:
            raise InputError('content must be text or a nonempty ordered content list')
        if role == 'system':
            if '\0' in text:
                raise InputError('Message content must not contain NUL')
            try:
                text.encode('utf-8')
            except UnicodeError as exc:
                raise InputError('Message content must be valid UTF-8') from exc
            if '<｜' in text or '<|' in text:
                raise InputError('Model control markers must not occur in message content')
            copied.append({'role': role, 'content': text.strip()})
        else:
            if not text.strip() and not (index == len(messages) - 1 and media is not None):
                raise InputError('Text content must be nonempty')
            copied.append({'role': role, 'content': text or '.'})
    return copied, media, (before, after), item_video_options


class LanguageModel:
    """No implicit conversation history. A caller supplies messages for each request."""

    def __init__(self, model_dir, *, runtime=None, max_concurrency=1, async_init=False,
                 video_decode_workers=None):
        if type(async_init) is not bool:
            raise InputError('async_init must be a bool', operation='from_pretrained')
        if type(max_concurrency) is not int or not 1 <= max_concurrency <= 64:
            raise InputError('max_concurrency must be a positive integer in [1, 64]', operation='from_pretrained')
        if video_decode_workers is not None:
            if type(video_decode_workers) is not int or not 1 <= video_decode_workers <= 8:
                raise InputError('video_decode_workers must be an integer in [1, 8]', operation='from_pretrained')
        self._engine = _VLMModel(
            model_dir,
            runtime=runtime,
            max_concurrency=max_concurrency,
            async_init=async_init,
            video_decode_workers=video_decode_workers,
        )
        cfg = self._engine.query_config()
        ctx = self._engine.info()['context_tokens']
        self._capabilities = Capabilities(
            max_concurrency=max_concurrency,
            async_init=async_init,
            context_capacity=ctx,
            video_preprocessing=cfg.get('video_preprocessing'),
            video_decode_workers=cfg.get('video_decode_workers', 2),
        )

    @classmethod
    def from_pretrained(cls, model_dir, *, runtime=None, max_concurrency=1, async_init=False,
                        video_decode_workers=None):
        return cls(
            model_dir,
            runtime=runtime,
            max_concurrency=max_concurrency,
            async_init=async_init,
            video_decode_workers=video_decode_workers,
        )

    @property
    def capabilities(self):
        return self._capabilities

    @property
    def max_concurrency(self):
        return int(self._capabilities['max_concurrency'])

    @property
    def runtime(self):
        return self._engine.runtime

    @property
    def generation_config(self):
        return self._engine.generation_config

    def inspect_video(self, path):
        """Inspect MP4/MOV container metadata without decoding pixels (<20 ms)."""
        return self._engine.inspect_video(path)

    def preprocess_video(self, path, *, video_options=None, include_frames=False):
        """Run native pandora-video Mage-VL codec preprocessing without running ViT/LM."""
        return self._engine.preprocess_video(
            path, video_options=video_options, include_frames=include_frames
        )

    def count_tokens(self, messages, *, video_options=None, past_key_values=None, max_new_tokens=None):
        """Count prompt + video tokens without decoding video pixels."""
        if past_key_values is not None and not isinstance(past_key_values, DynamicCache):
            raise InputError('past_key_values must be this SDK DynamicCache')
        if video_options is not None and not isinstance(video_options, Mapping):
            raise InputError('video_options must be a mapping or None')
        copied, visual, visual_text, item_vopt = _adapt_messages(messages)
        merged_vopt = dict(video_options) if video_options is not None else {}
        if item_vopt:
            merged_vopt.update(item_vopt)
        return self._engine.count_tokens(
            copied,
            visual=visual,
            visual_text=visual_text if visual is not None else None,
            video_options=merged_vopt or None,
            past_key_values=past_key_values,
            max_new_tokens=max_new_tokens,
        )

    def generate_stream(
        self,
        messages,
        *,
        max_new_tokens=None,
        do_sample=None,
        temperature=None,
        top_p=None,
        top_k=None,
        repetition_penalty=None,
        presence_penalty=None,
        frequency_penalty=None,
        seed=None,
        thinking=False,
        return_audio=False,
        past_key_values=None,
        video_options=None,
        video_target_canvas=None,
        video_group_size=None,
        video_images_per_group=None,
    ):
        if type(thinking) is not bool:
            raise InputError('thinking must be a bool')
        if thinking:
            raise UnsupportedFeatureError('thinking=True is not supported by Mage-VL')
        if type(return_audio) is not bool:
            raise InputError('return_audio must be a bool')
        if return_audio:
            raise UnsupportedFeatureError('This SDK outputs text, not audio')
        if past_key_values is not None and not isinstance(past_key_values, DynamicCache):
            raise InputError('past_key_values must be this SDK DynamicCache')
        if video_options is not None and not isinstance(video_options, Mapping):
            raise InputError('video_options must be a mapping or None')
        copied, visual, visual_text, item_vopt = _adapt_messages(messages)
        merged_vopt = dict(video_options) if video_options is not None else {}
        if item_vopt:
            merged_vopt.update(item_vopt)
        media_args = {} if visual is None else {visual[0] + 's': visual[1]}
        return self._engine.generate_stream(
            messages=copied,
            **media_args,
            max_new_tokens=max_new_tokens,
            do_sample=do_sample,
            temperature=temperature,
            top_p=top_p,
            top_k=top_k,
            repetition_penalty=repetition_penalty,
            presence_penalty=presence_penalty,
            frequency_penalty=frequency_penalty,
            seed=seed,
            _visual_text=visual_text if visual is not None else None,
            _cache=past_key_values,
            video_options=merged_vopt or None,
            video_target_canvas=video_target_canvas,
            video_group_size=video_group_size,
            video_images_per_group=video_images_per_group,
        )

    def generate(
        self,
        messages,
        *,
        max_new_tokens=None,
        do_sample=None,
        temperature=None,
        top_p=None,
        top_k=None,
        repetition_penalty=None,
        presence_penalty=None,
        frequency_penalty=None,
        seed=None,
        thinking=False,
        return_audio=False,
        past_key_values=None,
        video_options=None,
        video_target_canvas=None,
        video_group_size=None,
        video_images_per_group=None,
    ):
        with self.generate_stream(
            messages,
            max_new_tokens=max_new_tokens,
            do_sample=do_sample,
            temperature=temperature,
            top_p=top_p,
            top_k=top_k,
            repetition_penalty=repetition_penalty,
            presence_penalty=presence_penalty,
            frequency_penalty=frequency_penalty,
            seed=seed,
            thinking=thinking,
            return_audio=return_audio,
            past_key_values=past_key_values,
            video_options=video_options,
            video_target_canvas=video_target_canvas,
            video_group_size=video_group_size,
            video_images_per_group=video_images_per_group,
        ) as stream:
            for _ in stream:
                pass
            return stream.result

    def close(self):
        self._engine.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class VideoPacketModel:
    """Documented public extension for the paced finite-video application.

    Packet delivery and independent windows use the same core as LanguageModel.
    There is no cross-window conversational memory. Request-local KV/prefill is
    an internal native optimization and is retained.
    """

    def __init__(
        self,
        model_dir,
        *,
        runtime=None,
        max_output_tokens=256,
        max_output_words=60,
        do_sample=None,
        repetition_penalty=None,
    ):
        from ._generation import resolve_generation
        parameters = resolve_generation(
            dict(
                max_new_tokens=256 if max_output_tokens is None else max_output_tokens,
                do_sample=do_sample,
                repetition_penalty=repetition_penalty,
            )
        )
        self._engine = _PacketEngine(
            model_dir,
            runtime=runtime,
            max_output_tokens=parameters['max_new_tokens'],
            max_output_words=max_output_words,
        )
        try:
            self._engine.configure_packet_generation(parameters)
        except BaseException:
            self._engine.close()
            raise

    @property
    def runtime(self):
        return self._engine.runtime

    def info(self):
        return self._engine.info()

    def stats(self):
        return self._engine.stats()

    def open_stream(self, *args, **kwargs):
        return self._engine.open_stream(*args, **kwargs)

    def enqueue(self, *args, **kwargs):
        return self._engine.enqueue(*args, **kwargs)

    def feed(self, *args, **kwargs):
        return self._engine.feed(*args, **kwargs)

    def enqueue_window(self, *args, **kwargs):
        return self._engine.enqueue_window(*args, **kwargs)

    def next(self, **kwargs):
        return self._engine.next(**kwargs)

    def finish_input(self):
        return self._engine.finish_input()

    def read_text(self, *args, **kwargs):
        return self._engine.read_text(*args, **kwargs)

    def read_event(self):
        return self._engine.read_event()

    def reset(self):
        return self._engine.reset()

    def abort(self, *args):
        return self._engine.abort(*args)

    def close(self):
        return self._engine.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
