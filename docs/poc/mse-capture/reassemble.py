# init (ftyp+moov) once, then moof+mdat fragments sorted by tfdt, duplicates dropped.
import sys, struct
def boxes(b, o, end):
    while o < end:
        sz, t = struct.unpack('>I4s', b[o:o+8]); h = 8
        if sz == 1: sz = struct.unpack('>Q', b[o+8:o+16])[0]; h = 16
        yield t.decode('latin1'), o, o+h, o+sz; o += sz
def tfdt(b, c, e):
    for t2, s2, c2, e2 in boxes(b, c, e):
        if t2 == 'traf':
            for t3, s3, c3, e3 in boxes(b, c2, e2):
                if t3 == 'tfdt':
                    v = b[c3]; return struct.unpack('>Q' if v else '>I', b[c3+4:c3+12 if v else c3+8])[0]
b = open(sys.argv[1], 'rb').read(); init = b''; frags = {}; cur = None; inits = 0
for t, s, c, e in boxes(b, 0, len(b)):
    if t in ('ftyp', 'moov'):
        if t == 'ftyp': inits += 1
        if inits == 1: init += b[s:e]
    elif t == 'moof': cur = tfdt(b, c, e); frags.setdefault(cur, b''); frags[cur] = b[s:e] if not frags[cur] else frags[cur]; dup = len(frags[cur]) > e - s
    elif t == 'mdat' and cur is not None and not dup: frags[cur] += b[s:e]
keys = sorted(frags)
open(sys.argv[2], 'wb').write(init + b''.join(frags[k] for k in keys))
print(sys.argv[1], 'init copies', inits, 'fragments', len(keys))
