"""
The released LocalVQE models, which are downloaded when they are used for the first time.
"""

import hashlib
import os
import urllib.request

DEFAULT_MODEL = "v1.2"
MODEL_URL = "https://huggingface.co/LocalAI-io/LocalVQE/resolve/main/"

# name: (file, SHA-256)
# v1.4-aec is left out: it does not remove echo that arrives late, and in SIC that is normal.
MODELS = {
    # Removes echo, noise and reverberation
    "v1.2": (
        "localvqe-v1.2-1.3M-f32.gguf",
        "4856ecf5f522b23fb2bc5caeac81f323c0ef1c4c156a9c7d40a6adbe092ba9ce",
    ),
    # The same, with better noise suppression for about twice the CPU time
    "v1.3": (
        "localvqe-v1.3-4.8M-f32.gguf",
        "c4f7912485c32cfc206c536f2f050b52513f2f613fdbc616391f6b26ab1d51ec",
    ),
}


def get_model_path(model=None):
    """
    Find a model, and download it if this machine does not have it yet.

    :param model: A name in MODELS or the path of a .gguf file. Default: $LOCALVQE_MODEL, or else DEFAULT_MODEL
    :type model: str
    :return: The path of the model
    :rtype: str
    """
    model = model or os.environ.get("LOCALVQE_MODEL") or DEFAULT_MODEL
    if model not in MODELS:
        path = os.path.expanduser(model)
        if not os.path.isfile(path):
            raise ValueError(
                "LocalVQE model {} is not a file, and not one of {}".format(model, ", ".join(MODELS))
            )
        return path

    file_name, checksum = MODELS[model]
    path = os.path.join(os.path.expanduser("~"), ".cache", "sic", "models", file_name)
    if not os.path.isfile(path):
        _download(MODEL_URL + file_name, path, checksum)
    return path


def _download(url, path, checksum):
    """Download a file. It only appears under its own name when it is complete and correct."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary_path = "{}.{}.part".format(path, os.getpid())
    try:
        with urllib.request.urlopen(url, timeout=30) as response, open(temporary_path, "wb") as file:
            data = response.read()
            file.write(data)
        if hashlib.sha256(data).hexdigest() != checksum:
            raise ValueError("The checksum of the file is wrong")
        os.replace(temporary_path, path)
    except (OSError, ValueError) as e:
        raise RuntimeError(
            "Could not download the LocalVQE model. Try again, or download {} yourself and save it as {} ({})".format(
                url, path, e
            )
        ) from e
    finally:
        if os.path.exists(temporary_path):
            os.remove(temporary_path)
