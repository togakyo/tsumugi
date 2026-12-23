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
