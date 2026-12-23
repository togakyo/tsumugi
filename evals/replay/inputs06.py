"""Read only the specified upstream blobs. No checkout or project execution."""
from hashlib import sha256
import json
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
CACHE = HERE.parent / 'results' / 'sources06'
PINS = HERE / 'history-06-sources.json'
CAR = 'androidx/androidx'
NOTE = 'Automattic/simplenote-android'
ROOT = {CAR: 'car/app/app/src/main/java/androidx/car/app/model/',
        NOTE: 'Simplenote/src/main/java/com/automattic/simplenote/'}
CASES = {
    'car': (CAR, '4728af86d8708d7714b2d47ab6f532b23bc8a7cc', 'b160bb6794d197f05e4841af09538401fd242018',
            [n+'.java' for n in ('PaneTemplate','Banner','BannerElement','BannerSection','BannerStyle','SectionedItemTemplate')]),
    'hash': (CAR, 'fe1935f19bcd40c78bf7c3e2250ea03b5c7328ef', '98e4168399c0a9f1155d5d5ae81449694c07a196',
             ['CondensedItem.java']),
    'widget': (NOTE, '6cfd871b3aaeb9200998fbe522bef185eaefdbd1', '73dded2e9d18c5704409f2466d118c86c0aa5d51',
               ['NoteWidget'+color+suffix+'.java' for color in ('Light','Dark') for suffix in ('','ConfigureActivity')]
               + ['models/Note.java']),
    'markdown': (NOTE, 'bab323fd57decc1a243c77ed85cdec3958c2cf04', 'd56eb7f435e658fcbd1b72d8bb56f49b602d4252',
                 ['NoteMarkdownFragment.kt'])}


def files():
    for case, (repo, parent, target, names) in CASES.items():
        for role, ref in [('parent', parent), ('target', target)]:
            for name in names:
                key = f'{case}/{role}/{name}'
                yield key, f'https://raw.githubusercontent.com/{repo}/{ref}/{ROOT[repo]}{name}'


def read(key):
    data = (CACHE / key).read_bytes()
    if sha256(data).hexdigest() != json.loads(PINS.read_text())[key]:
        raise ValueError('Source drift: ' + key)
    return data.decode()


if __name__ == '__main__':
    pins = json.loads(PINS.read_text())
    for key, url in files():
        with urlopen(url, timeout=30) as response:
            data = response.read(250001)
            if response.url != url or len(data) > 250000 or sha256(data).hexdigest() != pins[key]:
                raise ValueError('Unverified source: ' + key)
        dest = CACHE / key
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_bytes(data)
