"""Fixed data-only inputs. No checkout, dependencies or upstream test execution."""
from pathlib import Path
from hashlib import sha256
from urllib.request import urlopen
import json

HERE = Path(__file__).resolve().parent
CACHE = HERE.parent / 'results' / 'sources'
SOURCES = {
    'car': ('androidx/androidx', 'car/app/app/src/main/java/androidx/car/app/model/Action.java',
            'fd1171345fa3643953ba46290cf27ca69b771c6b', 'b81ad580a3eefeaa7e6e672d9dc3339e6743c539'),
    'http': ('python/cpython', 'Lib/http/__init__.py',
             '13c309f1101dc86ca0138f239d45cb009d0e898d', '0ed778835d34bc1f39d2c6cdbc0c1709f6bcfd61'),
    'slug': ('django/django', 'django/utils/text.py',
             '3111b434e76e68a0c1bdb0e3f0c599b249b173ad', '0382ecfe020b4c51b4c01e4e9a21892771e66941'),
    # history-02, held out: never shown to a model in history-01.
    'media_row': ('androidx/androidx', 'car/app/app/src/main/java/androidx/car/app/model/Action.java',
                  'b81ad580a3eefeaa7e6e672d9dc3339e6743c539', 'da8af5481048e3dbfacea013bc0e5a2391609e9d'),
    'equality': ('androidx/androidx', 'car/app/app/src/main/java/androidx/car/app/model/Action.java',
                 'dfba882dc7bd28aa4e7febb9c51b9a62fdfb14d0', 'b3f98a57c3a193f8a0b6677be180511c9085f6e5'),
}


def read(case, index, fetch=False):
    repo, path, *refs = SOURCES[case]
    name = refs[index]
    dest = CACHE / name
    if fetch:
        url = f'https://raw.githubusercontent.com/{repo}/{name}/{path}'
        with urlopen(url, timeout=20) as response:
            if response.url != url:
                raise ValueError('unexpected redirect')
            data = response.read(250001)
    else:
        data = dest.read_bytes()
    if len(data) > 250000 or sha256(data).hexdigest() != json.loads((HERE / 'pins.json').read_text())[name]:
        raise ValueError(f'Unverified input {name}')
    if fetch:
        CACHE.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return data.decode()


if __name__ == '__main__':
    for case in SOURCES:
        for i in range(2):
            read(case, i, fetch=True)
        print(case, 'verified')
