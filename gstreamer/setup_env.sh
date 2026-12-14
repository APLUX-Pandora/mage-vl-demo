#!/usr/bin/env bash
# Source this file to add the Mage-VL GStreamer plugins and SDK libraries to the environment:
#   source gstreamer/setup_env.sh

_PANDORA_GST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_PANDORA_REPO_ROOT="$(cd "${_PANDORA_GST_DIR}/.." && pwd)"
_PANDORA_SDK_LIB="${_PANDORA_REPO_ROOT}/sdk/lib"
_PANDORA_QNN_ROOT="${PANDORA_QNN_ROOT:-${_PANDORA_SDK_LIB}/qnn248}"

_PANDORA_RUNTIME_LIB=""
_pandora_find_runtime_dir() {
    local _cand _py _dir
    if [ -n "${VIRTUAL_ENV:-}" ]; then
        for _cand in "${VIRTUAL_ENV}"/lib/python*/site-packages/pandora_runtime; do
            if [ -f "${_cand}/libpandora_runtime.so.5" ]; then
                printf '%s' "${_cand}"
                return 0
            fi
        done
    fi
    for _cand in "${_PANDORA_REPO_ROOT}/.venv"/lib/python*/site-packages/pandora_runtime; do
        if [ -f "${_cand}/libpandora_runtime.so.5" ]; then
            printf '%s' "${_cand}"
            return 0
        fi
    done
    for _py in python3 python; do
        if command -v "${_py}" >/dev/null 2>&1; then
            _dir="$("${_py}" -c 'import pathlib, pandora_runtime; print(pathlib.Path(pandora_runtime.__file__).parent)' 2>/dev/null || true)"
            if [ -n "${_dir}" ] && [ -f "${_dir}/libpandora_runtime.so.5" ]; then
                printf '%s' "${_dir}"
                return 0
            fi
        fi
    done
    for _cand in         "${HOME}/.local"/lib/python*/site-packages/pandora_runtime         /usr/local/lib/python*/dist-packages/pandora_runtime         /usr/local/lib/python*/site-packages/pandora_runtime         /usr/lib/python*/dist-packages/pandora_runtime; do
        if [ -f "${_cand}/libpandora_runtime.so.5" ]; then
            printf '%s' "${_cand}"
            return 0
        fi
    done
    return 1
}
_PANDORA_RUNTIME_LIB="$(_pandora_find_runtime_dir || true)"
unset -f _pandora_find_runtime_dir

export GST_PLUGIN_PATH="${_PANDORA_GST_DIR}/plugins${GST_PLUGIN_PATH:+:${GST_PLUGIN_PATH}}"
export LD_LIBRARY_PATH="${_PANDORA_SDK_LIB}${_PANDORA_RUNTIME_LIB:+:${_PANDORA_RUNTIME_LIB}}:${_PANDORA_QNN_ROOT}/host:/usr/local/lib${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
export PANDORA_QNN_DIR="${PANDORA_QNN_DIR:-${_PANDORA_QNN_ROOT}/host}"

if [ -z "${ADSP_LIBRARY_PATH:-}" ]; then
    _SOC_ID=""
    [ -r /sys/devices/soc0/soc_id ] && _SOC_ID="$(cat /sys/devices/soc0/soc_id 2>/dev/null || true)"
    case "${_SOC_ID}" in
        603|519|676) _DSP_ARCH="v73" ;;
        702|675)     _DSP_ARCH="v75" ;;
        *)           _DSP_ARCH="v73" ;;
    esac
    if [ -d "${_PANDORA_QNN_ROOT}/dsp/${_DSP_ARCH}" ]; then
        export ADSP_LIBRARY_PATH="${_PANDORA_QNN_ROOT}/dsp/${_DSP_ARCH};/usr/lib/rfsa/adsp;/dsp"
    else
        export ADSP_LIBRARY_PATH="/usr/lib/rfsa/adsp;/dsp"
    fi
fi
