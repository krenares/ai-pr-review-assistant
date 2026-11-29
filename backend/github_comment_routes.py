"""Local comment preparation and explicit opt-in publication HTTP boundary."""
import asyncio
import json
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from database import DatabaseError
from github_service import GitHubError
from review_persistence_service import get_review_store, ReviewPersistenceService
from github_comments import get_comment_service, CommentService, PreviewInput, PublishInput
from github_comment_gateway import CommentError

router=APIRouter(prefix='/api/reviews/{review_id}/github-comments',tags=['GitHub comment previews'])

async def payload(request,model):
    try:
        if request.headers.get('content-type','').split(';')[0].strip()!='application/json':raise ValueError()
        data=bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data)>128_000:raise ValueError()
        def unique(pairs):
            result={}
            for k,v in pairs:
                if k in result:raise ValueError()
                result[k]=v
            return result
        return model.model_validate(json.loads(data,object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in ()).throw(ValueError())))
    except (ValueError,TypeError,ValidationError):raise HTTPException(422,'Invalid or oversized comment selection. No comment was posted.') from None

def error(exc):
    if isinstance(exc,CommentError):return HTTPException(exc.status,exc.message)
    return HTTPException(503,'Comment preparation or publication is unavailable. No automatic retry was made. If publication was attempted, inspect GitHub before any manual action.')

@router.post('/prepare')
async def prepare(review_id:UUID,store:ReviewPersistenceService=Depends(get_review_store),service:CommentService=Depends(get_comment_service)):
    try:
        review=await run_in_threadpool(store.get,review_id)
        if review is None:raise HTTPException(404,'Saved review not found.')
        async with asyncio.timeout(60):return await service.prepare(review)
    except (CommentError,GitHubError,DatabaseError,ValidationError,OSError,TimeoutError) as exc:raise error(exc) from None

@router.post('/preview')
async def preview(review_id:UUID,request:Request,service:CommentService=Depends(get_comment_service)):
    data=await payload(request,PreviewInput)
    try:
        async with asyncio.timeout(60):return await service.preview(review_id,data)
    except (CommentError,GitHubError,ValidationError,OSError,TimeoutError) as exc:raise error(exc) from None

@router.post('/publish')
async def publish(review_id:UUID,request:Request,service:CommentService=Depends(get_comment_service)):
    data=await payload(request,PublishInput)
    try:
        async with asyncio.timeout(60):return await service.publish(review_id,data,request.headers.get('origin'),request.headers.get('x-github-comment-confirmation'))
    except (CommentError,GitHubError,ValidationError,OSError,TimeoutError) as exc:raise error(exc) from None
