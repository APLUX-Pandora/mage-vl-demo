"""Explicit process/model-bound lease on native Genie KV state."""
import ctypes as C
import json
import os
import threading
from ._generation import InputError, BusyError, ClosedError, UnsupportedFeatureError

BACKEND_CLEANUP_ERRORS = (-4, -6)
MAX_CACHE_TURNS = 512
DEFAULT_CONTEXT_TOKENS = 4096


class _CacheInfo(C.Structure):
    _fields_ = [
        ('struct_size', C.c_uint32),
        ('valid', C.c_uint32),
        ('cache_id', C.c_uint64),
        ('cached_tokens', C.c_uint64),
        ('backend_tokens', C.c_uint64),
        ('turns', C.c_uint64),
        ('reused_tokens', C.c_uint64),
        ('last_prompt_tokens', C.c_uint64),
        ('last_generated_tokens', C.c_uint64),
        ('system_tokens', C.c_uint64),
        ('context_capacity', C.c_uint64),
        ('context_usable_tokens', C.c_uint64),
        ('remaining_tokens', C.c_uint64),
        ('turn_tokens_count', C.c_uint32),
        ('reserved_cache', C.c_uint32),
        ('turn_tokens', C.c_uint64 * MAX_CACHE_TURNS),
    ]


class DynamicCache:
    """Explicit native KV conversation lease. Close streams, caches, model, then Runtime."""

    def __init__(self):
        self._pid = os.getpid()
        self._lock = threading.RLock()
        self._owner = None
        self._id = 0
        self._closed = False
        self._invalid = False
        self._busy = False
        self._last = {}
        self._release_failed = False

    def _check(self, owner=None):
        if os.getpid() != self._pid:
            raise InputError('Cache inherited across fork; create a new cache after spawn/exec')
        if self._closed:
            raise ClosedError('Cache is closed')
        if self._invalid:
            raise InputError('Cache chain ended; call cache.reset() or close it and create a new DynamicCache')
        if owner is not None and self._owner is not None and self._owner is not owner:
            raise InputError('Cache belongs to a different model instance')
        if self._busy:
            raise BusyError('Close the active stream before accessing its cache')

    def _bind(self, owner):
        with self._lock:
            self._check(owner)
            self._owner = owner
            self._busy = True

    def _begin_native(self):
        if not self._id:
            value = C.c_uint64()
            try:
                self._owner._check(
                    self._owner._lib.mage_vl_cache_begin(self._owner._handle, C.byref(value))
                )
            finally:
                self._id = value.value

    def _native_status(self):
        value = _CacheInfo()
        value.struct_size = C.sizeof(value)
        self._owner._check(
            self._owner._lib.mage_vl_cache_get_info(self._owner._handle, self._id, C.byref(value))
        )
        turn_count = min(int(value.turn_tokens_count), MAX_CACHE_TURNS)
        return {
            'valid': bool(value.valid),
            'cache_id': int(value.cache_id),
            'cached_tokens': int(value.cached_tokens),
            'backend_tokens': int(value.backend_tokens),
            'turns': int(value.turns),
            'reused_tokens': int(value.reused_tokens),
            'last_prompt_tokens': int(value.last_prompt_tokens),
            'last_generated_tokens': int(value.last_generated_tokens),
            'system_tokens': int(value.system_tokens),
            'context_capacity': int(value.context_capacity),
            'context_usable_tokens': int(value.context_usable_tokens),
            'remaining_tokens': int(value.remaining_tokens),
            'turn_tokens': [int(value.turn_tokens[i]) for i in range(turn_count)],
        }

    def status(self):
        if os.getpid() != self._pid:
            raise InputError('Cache belongs to another process')
        if self._closed:
            raise ClosedError('Cache is closed')
        with self._lock:
            if self._busy:
                raise BusyError('Close the active stream before querying cache status')
            if self._id and self._owner is not None:
                if getattr(self._owner, '_max_concurrency', 1) == 1:
                    with self._owner._request_lock:
                        if self._busy:
                            raise BusyError('Close the active stream before querying cache status')
                        state = self._native_status()
                else:
                    state = self._native_status()
                state['valid'] = bool(state['valid']) and not self._invalid
                return state
            ctx = (
                self._owner.info()['context_tokens']
                if self._owner is not None and self._owner._handle
                else DEFAULT_CONTEXT_TOKENS
            )
            base = {
                'valid': not self._invalid,
                'cache_id': 0,
                'cached_tokens': 0,
                'backend_tokens': 0,
                'turns': 0,
                'reused_tokens': 0,
                'last_prompt_tokens': 0,
                'last_generated_tokens': 0,
                'system_tokens': 0,
                'context_capacity': ctx,
                'context_usable_tokens': ctx,
                'remaining_tokens': ctx,
                'turn_tokens': [],
            }
            base.update(self._last)
            return base

    def query(self):
        """Return Plan-A structured KV cache context accounting including system_tokens and turn_tokens."""
        st = self.status()
        return {
            'turns': int(st['turns']),
            'logical_history_tokens': int(st['cached_tokens']),
            'system_tokens': int(st['system_tokens']),
            'turn_tokens': list(st['turn_tokens']),
            'context_capacity': int(st['context_capacity']),
            'context_usable_tokens': int(st['context_usable_tokens']),
            'remaining_tokens': int(st['remaining_tokens']),
            'valid': bool(st['valid']),
        }

    def reset(self):
        from ._engine import SDKError
        """Clear the entire conversation KV cache (including system) on this cache's slot only.

        Does not affect other concurrent DynamicCache instances or touch NPU compute.
        Also recovers an invalidated (valid=False) cache back to an empty valid state.
        """
        if os.getpid() != self._pid:
            raise InputError('Cache belongs to another process')
        if self._closed:
            raise ClosedError('Cache is closed')
        with self._lock:
            if self._busy:
                raise BusyError('Close the active stream before calling cache.reset()')
            owner = self._owner
            if self._id and owner is not None:
                if getattr(owner, '_max_concurrency', 1) == 1:
                    with owner._request_lock:
                        if self._busy:
                            raise BusyError('Close the active stream before calling cache.reset()')
                        rc = owner._lib.mage_vl_cache_reset(owner._handle, self._id)
                        try:
                            owner._check(rc)
                        except SDKError as exc:
                            raise owner._native_error(exc, 'cache.reset') from exc
                else:
                    rc = owner._lib.mage_vl_cache_reset(owner._handle, self._id)
                    try:
                        owner._check(rc)
                    except SDKError as exc:
                        raise owner._native_error(exc, 'cache.reset') from exc
            self._invalid = False
            self._release_failed = False
            self._last = {}

    def save(self, path):
        from ._engine import SDKError
        """Persist this conversation's native KV cache snapshot to a new directory."""
        if os.getpid() != self._pid:
            raise InputError('Cache belongs to another process')
        if self._closed:
            raise ClosedError('Cache is closed')
        with self._lock:
            if self._busy:
                raise BusyError('Close the active stream before calling cache.save()')
            if self._invalid or not self._id or self._owner is None:
                raise InputError('Cannot save an empty or invalidated DynamicCache')
            owner = self._owner
            fn = getattr(owner._lib, 'mage_vl_cache_save', None)
            if fn is None:
                raise UnsupportedFeatureError('Loaded native library does not support cache snapshots')
            out_ptr = C.c_void_p()
            rc = fn(owner._handle, self._id, os.fsencode(os.fspath(path)), C.byref(out_ptr))
            try:
                try:
                    owner._check(rc)
                except SDKError as exc:
                    raise owner._native_error(exc, 'cache.save') from exc
                text = C.string_at(out_ptr.value).decode('utf-8') if out_ptr.value else '{}'
                return json.loads(text)
            finally:
                if out_ptr.value:
                    owner._lib.mage_vl_free_string(out_ptr)

    @classmethod
    def load(cls, path, model):
        from ._engine import SDKError
        """Restore a persisted KV snapshot directory onto a live LanguageModel."""
        owner = getattr(model, '_engine', model)
        if hasattr(owner, '_check_pid'):
            owner._check_pid()
        if not getattr(owner, '_handle', None):
            raise ClosedError('Model is closed')
        fn = getattr(owner._lib, 'mage_vl_cache_load', None)
        if fn is None:
            raise UnsupportedFeatureError('Loaded native library does not support cache snapshots')
        cid = C.c_uint64(0)
        out_ptr = C.c_void_p()
        rc = fn(owner._handle, os.fsencode(os.fspath(path)), C.byref(cid), C.byref(out_ptr))
        try:
            try:
                owner._check(rc)
            except SDKError as exc:
                raise owner._native_error(exc, 'cache.load') from exc
        finally:
            if out_ptr.value:
                owner._lib.mage_vl_free_string(out_ptr)
        cache = cls()
        cache._owner = owner
        cache._id = int(cid.value)
        with owner._request_lock:
            if hasattr(owner, '_live_caches'):
                owner._live_caches.add(cache)
            if getattr(owner, '_max_concurrency', 1) == 1:
                owner._cache_owner = cache
        return cache

    def _release_native(self):
        owner = self._owner
        status = owner._lib.mage_vl_cache_release(owner._handle, self._id)
        self._release_failed = status in BACKEND_CLEANUP_ERRORS
        if status == 0:
            self._id = 0
        owner._check(status)

    def _invalidate(self):
        with self._lock:
            self._invalid = True
            if self._id and self._owner is not None:
                if not self._release_failed:
                    try:
                        self._last = self._native_status()
                    except RuntimeError:
                        pass
                # In K=1 mode, preserve exact v1.0.0 contract: backend_tokens drops to 0 on invalidation.
                # Keep the native slot bound so cache.reset() can recover it on the same slot,
                # while cache.close() releases the lease cleanly.
                self._last.update(valid=False, backend_tokens=0)
            else:
                self._last.update(valid=False, backend_tokens=0)

    def close(self):
        if os.getpid() != self._pid:
            raise InputError('Cannot release an inherited cache')
        with self._lock:
            if self._closed:
                return
            if self._busy:
                raise BusyError('Close the active stream before cache.close()')
            owner = self._owner
            if owner is not None:
                with owner._request_lock:
                    if self._busy:
                        raise BusyError('Close the active stream before cache.close()')
                    if self._id:
                        self._release_native()
                    if getattr(owner, '_cache_owner', None) is self:
                        owner._cache_owner = None
                    if hasattr(owner, '_live_caches'):
                        owner._live_caches.discard(self)
            self._owner = None
            self._last = {}
            self._closed = True

    def __enter__(self):
        self._check()
        return self

    def __exit__(self, *_):
        self.close()
