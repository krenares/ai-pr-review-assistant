"""Session/CSRF-protected policy management; private quota visibility."""
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Response
from starlette.concurrency import run_in_threadpool
from auth_routes import current_principal, require_admin
from database import DatabaseError
from quota_service import get_quota_service, PolicyInput, QuotaError
router=APIRouter(tags=['Developer allowances'])
async def call(fn,*args):
    try:return await run_in_threadpool(fn,*args)
    except QuotaError as e:raise HTTPException(e.status,e.message) from None
    except DatabaseError:raise HTTPException(503,'Developer permissions are unavailable; migration 0007 may be pending.') from None
@router.get('/api/account/allowance')
async def allowance(response:Response,principal=Depends(current_principal),service=Depends(get_quota_service)):
    response.headers['Cache-Control']='no-store'
    return await call(service.snapshot,principal.id)
@router.get('/api/admin/allowances/{user_id}')
async def inspect_allowance(user_id:UUID,response:Response,admin=Depends(require_admin),service=Depends(get_quota_service)):
    response.headers['Cache-Control']='no-store'
    return await call(service.snapshot,user_id)
@router.post('/api/admin/allowances/{user_id}')
async def assign_allowance(user_id:UUID,body:PolicyInput,admin=Depends(require_admin),service=Depends(get_quota_service)):
    return await call(service.assign,admin,user_id,body)

def permission(action):
    async def check(principal=Depends(current_principal),service=Depends(get_quota_service)):
        await call(service.check,principal,action)
        return principal
    return check
fetch_permission=permission('fetch')
static_permission=permission('static')
ai_permission=permission('ai')
