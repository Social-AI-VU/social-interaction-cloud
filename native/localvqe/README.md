# sic-localvqe-native

The [LocalVQE](https://github.com/localai-org/LocalVQE) library, compiled for Windows, macOS and Linux, for the echo
cancellation service of the [Social Interaction Cloud](https://github.com/Social-AI-VU/social-interaction-cloud).
You do not install this package yourself. It comes with:

```bash
pip install "social-interaction-cloud[localvqe]"
```

On a platform without a ready-made wheel, pip compiles the library. That needs git and a C++17 compiler.

LocalVQE has the Apache 2.0 license and ggml the MIT license. Both are in the package.

## Releasing

Start the workflow "LocalVQE native library" by hand with "publish" on. To update LocalVQE, first change
`LOCALVQE_COMMIT` in `CMakeLists.txt` and the version in `pyproject.toml`.
