"""Run behind a local HTTPS reverse proxy; never expose the backend directly."""
import os
from urllib.parse import urlparse


def production_config():
    if len(os.environ.get('SECRET_KEY','')) < 32:
        raise ValueError('Set SECRET_KEY to a strong random value of at least 32 characters.')
    if os.environ.get('COOKIE_SECURE')!='1':
        raise ValueError('Set COOKIE_SECURE=1 for HTTPS hosting.')
    url=urlparse(os.environ.get('PUBLIC_BASE_URL',''))
    if url.scheme!='https' or not url.hostname or url.username or url.password or url.path not in ('','/') or url.query or url.fragment:
        raise ValueError('Set PUBLIC_BASE_URL to your HTTPS site origin.')
    return url.hostname


def main():
    host=production_config()
    from app import app
    from waitress import serve
    app.config['TRUSTED_HOSTS']=[host]
    serve(app,host='127.0.0.1',port=8000,threads=4,
          trusted_proxy='127.0.0.1',trusted_proxy_count=1,
          trusted_proxy_headers={'x-forwarded-for','x-forwarded-proto','x-forwarded-host'})


if __name__=='__main__': main()
