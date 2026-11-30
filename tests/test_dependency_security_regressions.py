"""Public JWT/form contracts retained across compatible dependency updates."""
from datetime import timedelta

from jose import jwt
from python_multipart import QuerystringParser

from app.core.config import settings
from app.core.security import create_access_token, decode_token


def test_jwt_roundtrip_expiration_and_wrong_signature():
    assert decode_token(create_access_token({'sub': '123', 'type': 'access'}))['sub'] == '123'
    assert decode_token(create_access_token({'sub': '123'}, timedelta(seconds=-1))) == {}
    foreign = jwt.encode({'sub': '123'}, 'synthetic-foreign-secret-not-for-production', algorithm=settings.ALGORITHM)
    assert decode_token(foreign) == {}


def test_jwt_decode_rejects_an_unconfigured_algorithm():
    algorithm = 'HS512' if settings.ALGORITHM != 'HS512' else 'HS256'
    token = jwt.encode({'sub': '123'}, settings.SECRET_KEY, algorithm=algorithm)
    assert decode_token(token) == {}


def test_form_parser_does_not_smuggle_a_semicolon_separated_field():
    fields = []
    parser = QuerystringParser({'on_field_start': lambda: fields.append([b'', b'']),
        'on_field_name': lambda data, start, end: fields[-1].__setitem__(0, fields[-1][0] + data[start:end]),
        'on_field_data': lambda data, start, end: fields[-1].__setitem__(1, fields[-1][1] + data[start:end])})
    parser.write(b'role=user&x=;role=admin')
    parser.finalize()
    assert fields == [[b'role', b'user'], [b'x', b';role=admin']]
