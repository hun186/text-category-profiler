"""Shared legacy digest semantics; no optional dependencies."""


def digest(data, method, hashlib):
    m = getattr(hashlib, method)()
    if data == None:
        return None
    try:
        m.update(data)
    except:
        data = data.encode('utf-8')
        m.update(data)
    return m.hexdigest()
