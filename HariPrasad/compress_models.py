"""Create lossless compressed sidecars; preserve original models as backups."""
import gzip
import os
import shutil
import tempfile
from pathlib import Path


def compress(path):
    target=path.with_suffix(path.suffix+'.gz')
    fd,name=tempfile.mkstemp(dir=path.parent,suffix='.tmp')
    try:
        with os.fdopen(fd,'wb') as destination, path.open('rb') as source:
            with gzip.GzipFile(fileobj=destination,mode='wb',compresslevel=3,mtime=0) as zipped:
                shutil.copyfileobj(source,zipped)
        os.replace(name,target)
    finally:
        if os.path.exists(name):os.unlink(name)
    return target


if __name__=='__main__':
    for name in ['stage1_crop_model.pkl','stage2_price_model.pkl']:
        source=Path(__file__).resolve().parent/name
        target=compress(source)
        print(f'{name}: {source.stat().st_size:,} -> {target.stat().st_size:,} bytes')
