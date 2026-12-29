from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("conquest-lsp")  # set in pyproject.toml
except PackageNotFoundError:  # run from a clone, without installing
    __version__ = "dev"
