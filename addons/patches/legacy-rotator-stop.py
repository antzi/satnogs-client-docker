#!/usr/bin/env python3
"""Guard an absent optional rotor worker in legacy SatNOGS client observers.

Apply only to an explicitly selected observer source file. Do not change any
station policy or rotor-enabled defaults. Newer clients may already guard it.
"""
import argparse
import ast
from pathlib import Path
OLD='        self.tracker_rot.trackstop()\n'
NEW='        if self.tracker_rot is not None:\n            self.tracker_rot.trackstop()\n'

def patch_source(source):
    if NEW in source:
        return source
    if source.count(OLD)!=1:
        raise ValueError('legacy observer rotor shutdown anchor changed')
    tree=ast.parse(source)
    method=next((n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='poll_gnu_proc_status'),None)
    if method is None or not any(isinstance(n,ast.Expr) and ast.unparse(n.value)=='self.tracker_rot.trackstop()' for n in method.body):
        raise ValueError('unguarded shutdown is not the expected legacy method')
    result=source.replace(OLD,NEW,1); ast.parse(result); return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('observer',type=Path);a=p.parse_args();s=a.observer.read_text();new=patch_source(s)
    if new!=s:a.observer.write_text(new)

if __name__=='__main__':main()
