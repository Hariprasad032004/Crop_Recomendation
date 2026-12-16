"""Lossless compression for trusted local model artifacts."""
import gzip
import pickle
from pathlib import Path


def load_model(path):
    path=Path(path)
    compressed=path.with_suffix(path.suffix+'.gz')
    if compressed.exists():
        with gzip.open(compressed,'rb') as stream:return pickle.load(stream)
    with path.open('rb') as stream:return pickle.load(stream)
