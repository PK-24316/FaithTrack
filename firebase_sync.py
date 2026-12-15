import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

AUTH_BASE = 'https://identitytoolkit.googleapis.com/v1'
TOKEN_URL = 'https://securetoken.googleapis.com/v1/token'
FIRESTORE_BASE = 'https://firestore.googleapis.com/v1'

ERROR_MESSAGES = {
    'EMAIL_EXISTS': 'That email address is already registered.',
    'INVALID_EMAIL': 'Please enter a valid email address.',
    'WEAK_PASSWORD': 'Password must be at least 6 characters long.',
    'EMAIL_NOT_FOUND': 'Email or password is incorrect.',
    'INVALID_PASSWORD': 'Email or password is incorrect.',
    'INVALID_LOGIN_CREDENTIALS': 'Email or password is incorrect.',
    'USER_DISABLED': 'This account has been disabled.',
    'TOO_MANY_ATTEMPTS_TRY_LATER': 'Too many attempts. Please wait a few minutes and try again.',
    'INVALID_ID_TOKEN': 'Your session expired. Please sign in again.',
    'CONFIGURATION_NOT_FOUND': 'Firebase Authentication is not enabled yet. In Firebase Console, open Authentication → Get started and enable Email/Password.',
    'API_KEY_INVALID': 'Firebase API key in environment variables is invalid. Check FIREBASE_API_KEY in Vercel.',
    'INVALID_OOB_CODE': 'That link is invalid or has expired.',
    'EXPIRED_OOB_CODE': 'That link has expired. Please request a new one.',
}


class FirebaseError(Exception):
    def __init__(self, code, message=None):
        self.code = code
        self.message = message or ERROR_MESSAGES.get(code, f'Authentication request failed ({code}). Please try again.')
        super().__init__(self.message)


def load_dotenv(path='.env'):
    if not os.path.exists(path):
        return
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, val = line.split('=', 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key:
                    os.environ.setdefault(key, val)
    except OSError:
        pass


DEFAULT_FIREBASE_API_KEY = 'AIzaSyB97zf2UjOGOFURdWqoy4o_9lSRwfKaaEU'
DEFAULT_FIREBASE_PROJECT_ID = 'faithtrack-35c2c'


def get_config():
    raw_key = (os.environ.get('FIREBASE_API_KEY') or '').strip().strip('"').strip("'")
    raw_pid = (os.environ.get('FIREBASE_PROJECT_ID') or '').strip().strip('"').strip("'")
    if not raw_key.startswith('AIza') or len(raw_key) < 30:
        raw_key = DEFAULT_FIREBASE_API_KEY
    if not raw_pid or ' ' in raw_pid:
        raw_pid = DEFAULT_FIREBASE_PROJECT_ID
    return {
        'api_key': raw_key,
        'project_id': raw_pid,
    }


def firebase_enabled():
    cfg = get_config()
    return bool(cfg['api_key'] and cfg['project_id'])


def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        if os.path.exists('/etc/ssl/cert.pem'):
            return ssl.create_default_context(cafile='/etc/ssl/cert.pem')
        return ssl.create_default_context()


def _request_json(url, method='POST', body=None, headers=None, timeout=8):
    hdrs = {'User-Agent': 'FaithTrack/1.0'}
    data = None
    if body is not None:
        data = json.dumps(body).encode('utf-8')
        hdrs['Content-Type'] = 'application/json'
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
            raw = resp.read().decode('utf-8')
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = ''
        try:
            raw = exc.read().decode('utf-8')
            err_payload = json.loads(raw) if raw else {}
        except Exception:
            err_payload = {}
        err_msg = err_payload.get('error', {}).get('message', '') if isinstance(err_payload, dict) else ''
        code = err_msg.split(':')[0].strip() if err_msg else f'HTTP_{exc.code}'
        raise FirebaseError(code) from exc
    except Exception as exc:
        raise FirebaseError('NETWORK_ERROR', 'Unable to reach Firebase right now. Please check your internet connection.') from exc


def firebase_sign_up(email, password, display_name=''):
    api_key = get_config()['api_key']
    res = _request_json(
        f'{AUTH_BASE}/accounts:signUp?key={urllib.parse.quote(api_key)}',
        body={'email': email, 'password': password, 'returnSecureToken': True},
    )
    id_token = res.get('idToken', '')
    if display_name and id_token:
        try:
            _request_json(
                f'{AUTH_BASE}/accounts:update?key={urllib.parse.quote(api_key)}',
                body={'idToken': id_token, 'displayName': display_name, 'returnSecureToken': False},
            )
        except FirebaseError:
            pass
    if id_token:
        firebase_send_verification(id_token)
    return {
        'uid': res.get('localId', ''),
        'id_token': id_token,
        'refresh_token': res.get('refreshToken', ''),
        'expires_at': time.time() + int(res.get('expiresIn', 3600)) - 60,
        'email_verified': False,
        'display_name': display_name,
    }


def firebase_sign_in(email, password):
    api_key = get_config()['api_key']
    res = _request_json(
        f'{AUTH_BASE}/accounts:signInWithPassword?key={urllib.parse.quote(api_key)}',
        body={'email': email, 'password': password, 'returnSecureToken': True},
    )
    id_token = res.get('idToken', '')
    info = firebase_lookup_user(id_token)
    return {
        'uid': res.get('localId', ''),
        'id_token': id_token,
        'refresh_token': res.get('refreshToken', ''),
        'expires_at': time.time() + int(res.get('expiresIn', 3600)) - 60,
        'email_verified': bool(info.get('emailVerified', False)),
        'display_name': info.get('displayName') or res.get('displayName') or '',
    }


def firebase_lookup_user(id_token):
    api_key = get_config()['api_key']
    res = _request_json(
        f'{AUTH_BASE}/accounts:lookup?key={urllib.parse.quote(api_key)}',
        body={'idToken': id_token},
    )
    users = res.get('users') or []
    return users[0] if users else {}


def firebase_send_verification(id_token):
    api_key = get_config()['api_key']
    return _request_json(
        f'{AUTH_BASE}/accounts:sendOobCode?key={urllib.parse.quote(api_key)}',
        body={'requestType': 'VERIFY_EMAIL', 'idToken': id_token},
    )


def firebase_send_password_reset(email):
    api_key = get_config()['api_key']
    return _request_json(
        f'{AUTH_BASE}/accounts:sendOobCode?key={urllib.parse.quote(api_key)}',
        body={'requestType': 'PASSWORD_RESET', 'email': email},
    )


def firebase_refresh_token(refresh_token):
    api_key = get_config()['api_key']
    data = urllib.parse.urlencode({'grant_type': 'refresh_token', 'refresh_token': refresh_token}).encode('utf-8')
    req = urllib.request.Request(
        f'{TOKEN_URL}?key={urllib.parse.quote(api_key)}',
        data=data,
        headers={'Content-Type': 'application/x-www-form-urlencoded', 'User-Agent': 'FaithTrack/1.0'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=8, context=_ssl_context()) as resp:
            res = json.loads(resp.read().decode('utf-8'))
        return {
            'id_token': res.get('id_token', ''),
            'refresh_token': res.get('refresh_token', refresh_token),
            'expires_at': time.time() + int(res.get('expires_in', 3600)) - 60,
        }
    except Exception as exc:
        raise FirebaseError('INVALID_ID_TOKEN') from exc


def _firestore_doc_url(uid):
    project_id = get_config()['project_id']
    safe_uid = urllib.parse.quote(uid, safe='')
    return f'{FIRESTORE_BASE}/projects/{project_id}/databases/(default)/documents/faithtrack_users/{safe_uid}'


def firestore_push_snapshot(uid, id_token, snapshot_dict):
    if not uid or not id_token or not firebase_enabled():
        return False
    url = _firestore_doc_url(uid)
    body = {
        'fields': {
            'snapshot': {'stringValue': json.dumps(snapshot_dict)},
            'updated_at': {'stringValue': snapshot_dict.get('updated_at', '')},
        }
    }
    _request_json(url, method='PATCH', body=body, headers={'Authorization': f'Bearer {id_token}'})
    return True


def firestore_pull_snapshot(uid, id_token):
    if not uid or not id_token or not firebase_enabled():
        return None
    url = _firestore_doc_url(uid)
    try:
        doc = _request_json(url, method='GET', headers={'Authorization': f'Bearer {id_token}'})
    except FirebaseError as exc:
        if exc.code in ('HTTP_404', 'NOT_FOUND'):
            return None
        raise
    fields = doc.get('fields') or {}
    raw = (fields.get('snapshot') or {}).get('stringValue')
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None
