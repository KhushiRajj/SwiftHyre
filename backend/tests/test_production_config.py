import pytest
from werkzeug.middleware.proxy_fix import ProxyFix

from swifthire import create_app
from swifthire.config import BaseConfig


def test_production_rejects_default_or_empty_secret_key():
    for invalid_secret in ('dev-secret-key', 'change-me', '', '   '):
        with pytest.raises(RuntimeError):
            create_app({'SWIFTHYRE_ENV': 'production', 'TESTING': False, 'SECRET_KEY': invalid_secret})


def test_production_normalizes_swifthire_env_casing_and_whitespace():
    with pytest.raises(RuntimeError):
        create_app({'SWIFTHYRE_ENV': ' Production ', 'TESTING': False, 'SECRET_KEY': 'change-me'})

    app = create_app(
        {
            'SWIFTHYRE_ENV': ' Production ',
            'TESTING': False,
            'SECRET_KEY': 'prod-strong-secret',
            'SWIFTHYRE_DATA_PATH': ':memory:',
        }
    )
    assert app.config['SESSION_COOKIE_SECURE'] is True
    assert isinstance(app.wsgi_app, ProxyFix)


def test_production_hardens_cookies_and_wraps_proxy_fix():
    app = create_app(
        {
            'SWIFTHYRE_ENV': 'production',
            'TESTING': False,
            'SECRET_KEY': 'prod-strong-secret',
            'SWIFTHYRE_DATA_PATH': ':memory:',
        }
    )

    assert app.config['SESSION_COOKIE_SECURE'] is True
    assert app.config['SESSION_COOKIE_HTTPONLY'] is True
    assert app.config['SESSION_COOKIE_SAMESITE'] == 'Lax'
    assert isinstance(app.wsgi_app, ProxyFix)
    assert app.wsgi_app.x_for == 1
    assert app.wsgi_app.x_proto == 1
    assert app.wsgi_app.x_host == 1


def test_base_config_defaults():
    assert BaseConfig.SWIFTHYRE_ENV == 'development'
    assert BaseConfig.DATABASE_URL == ''
    assert BaseConfig.S3_ENDPOINT_URL == ''
    assert BaseConfig.S3_REGION == 'us-east-1'
    assert BaseConfig.S3_BUCKET == ''
    assert BaseConfig.S3_ACCESS_KEY_ID == ''
    assert BaseConfig.S3_SECRET_ACCESS_KEY == ''
