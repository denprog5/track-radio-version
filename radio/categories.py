"""Folders inside Radio. The list is shared by all tracks, a track belongs to one folder at most."""
import json
import re
from uuid import uuid4

from .editing import draft_key

RESERVED = re.compile(r'(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?',re.I)


def problem(name,others=()):
    """Explain why a folder cannot have this name."""
    if not name.strip():
        return 'Введите название'
    if name!=name.strip() or name.endswith('.'):
        return 'Название не может заканчиваться точкой или пробелом'
    if re.search(r'[<>:"/\\|?*\x00-\x1f]',name):
        return 'В названии нельзя использовать < > : " / \\ | ? *'
    if RESERVED.fullmatch(name):
        return f'Windows не позволяет назвать папку «{name}»'
    if len(name)>60:
        return 'Название длиннее 60 символов'
    if name.casefold()=='radio':
        return 'Radio — общая папка, выберите другое название'
    if name.casefold() in (x.casefold() for x in others):
        return f'Категория «{name}» уже есть'


def new_id():
    return uuid4().hex[:12]


def load(settings):
    """Names by a permanent id, so a renamed category keeps its tracks."""
    result = {}
    try:
        for key,name in json.loads(settings.value('categories','[]')):
            if isinstance(key,str) and not problem(name,result.values()):
                result[key] = name
    except (ValueError,TypeError,AttributeError):
        pass
    return result


def save(settings,categories):
    settings.setValue('categories',json.dumps(list(categories.items())))
    settings.sync()


def assigned(settings,path,categories):
    """The category id of a track. A deleted category means the common folder."""
    key = settings.value(draft_key(path,'category'),'')
    return key if key in categories else ''


def assign(settings,path,key):
    if key:
        settings.setValue(draft_key(path,'category'),key)
    else:
        settings.remove(draft_key(path,'category'))
