from fastapi import HTTPException


def check(ok, why):
    if not ok:
        raise HTTPException(409, why)
