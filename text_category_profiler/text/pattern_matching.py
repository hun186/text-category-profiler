"""Dependency-light legacy first-match string and regex helpers."""

import re


def CheckStringWithPatterns(string, PatternList):
    for pat in PatternList:
        if pat in string:
            return True, pat
    return False, None


def CheckStringWithRePatterns(string, RePatternDict):
    '''
    RePatternDict = {
        "setn.com":["^((?!News.aspx).)*$"],
        "mirrormedia.mg":[".*/category/.*",
                         ".*/section/.*"],
                    ]
    '''
    for key in RePatternDict.keys():
        if key in string:
            for regex in RePatternDict[key]:
                if re.match(regex,string) != None:
                    return True, regex
    return False, None
