"""Dependency-free collection helpers shared by both stages and core."""


def UniqueList(InputList):
    result = []
    for x in InputList:
        if x not in result:
            result.append(x)
        else:
            continue
    return result


def ListCap(List1,List2):#Output:List1 intersect List2
    return list(set(List1) & set(List2))


def ListDiff(List1,List2):#Output:List1-List2
    s = set(List2)
    return [x for x in List1 if x not in s]


def wrap(s, w):
    return [s[i:i + w] for i in range(0, len(s), w)]


def OffsetWrap(s, StartOffset, ChunkUnit):
    return [s[i:i + ChunkUnit] for i in range(0, len(s), StartOffset)]


def SplitList(data, nChunks = 2):
    result = []
    nElemInSubList = int(len(data)/nChunks)
    cong = len(data) % nChunks
    #if len(data) % nChunks != 0:
        #nElemInSubList += 1
    for i in range(nChunks):
        if i <= cong-1:
            chunk = data[0:nElemInSubList+1]
            data = data[nElemInSubList+1:]
        else:
            chunk = data[0:nElemInSubList]
            data = data[nElemInSubList:]
        result.append(chunk)
    return result
    return [
        data[x:x+nElemInSubList]
        for x in range(0, len(data), nElemInSubList)]


def removekey(d, key):
    r = dict(d)
    del r[key]
    return r
