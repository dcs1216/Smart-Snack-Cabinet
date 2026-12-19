import os
from urllib.parse import quote, urlencode
from itsdangerous import URLSafeTimedSerializer, BadData
from config import PUBLIC_BASE_URL


def signer():
    key = os.environ["PHOTO_SIGNING_KEY"]
    return URLSafeTimedSerializer(key, salt="snack-photo-v1")


def signed_photo_url(filename):
    token = signer().dumps(filename)
    query = urlencode({"token": token})
    return f"{PUBLIC_BASE_URL}/photos/{quote(filename, safe='')}?{query}"


def valid_photo_token(filename, token):
    try:
        return signer().loads(token, max_age=86400) == filename
    except (BadData, KeyError):
        return False
