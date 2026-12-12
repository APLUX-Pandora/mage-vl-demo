"""Pandora Mage-VL: LM v2 API (unified video preprocessing, G8.6 concurrency) and finite-video packet extension."""
from ._language import LanguageModel, VideoPacketModel
from ._cache import DynamicCache
from ._runtime import Runtime, CpuOptions, QnnOptions
from ._generation import (
    GenerationResult,
    GenerationUpdate,
    VideoPreprocessResult,
    GenerationError,
    InputError,
    UnsupportedFeatureError,
    BusyError,
    ClosedError,
    InferenceError,
)
from ._engine import resolve_model_dir, SDKError, WouldBlock

__all__ = [
    'VideoSource',
    'DynamicCache',
    'LanguageModel',
    'VideoPacketModel',
    'Runtime',
    'CpuOptions',
    'QnnOptions',
    'GenerationResult',
    'GenerationUpdate',
    'VideoPreprocessResult',
    'GenerationError',
    'InputError',
    'UnsupportedFeatureError',
    'BusyError',
    'ClosedError',
    'InferenceError',
    'resolve_model_dir',
    'SDKError',
    'WouldBlock',
]


def __getattr__(name):
    if name == 'VideoSource':
        from ._video import VideoSource
        return VideoSource
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
