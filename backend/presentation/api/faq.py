"""HTTP contract for FAQ operations."""

from fastapi import APIRouter, Depends, Request

from backend.application.faq import FaqRepository, FaqService
from backend.application.ports import MemberDirectory
from backend.application.schemas import DetailOutput, FaqListOutput, FaqOutput, FaqWriteInput
from backend.domain.models.session import SessionData
from backend.presentation.api.auth import get_members, require_session

router = APIRouter(tags=["FAQs"])


async def get_faq_repository(request: Request, session: SessionData = Depends(require_session)):
    async with request.app.state.faqs(session) as repository:
        yield repository


def get_service(
    session: SessionData = Depends(require_session),
    members: MemberDirectory = Depends(get_members),
    repository: FaqRepository = Depends(get_faq_repository),
) -> FaqService:
    return FaqService(session, members, repository)


@router.get("/faqs", response_model=FaqListOutput)
async def list_faqs(
    q: str = "", limit: int = 20, offset: int = 0, service: FaqService = Depends(get_service)
):
    return await service.search(q, limit, offset)


@router.post("/faqs", status_code=201, response_model=FaqOutput)
async def create_faq(faq_data: FaqWriteInput, service: FaqService = Depends(get_service)):
    return await service.create(faq_data)


@router.get("/faqs/{faq_id}", response_model=FaqOutput)
async def get_faq(faq_id: str, service: FaqService = Depends(get_service)):
    return await service.get(faq_id)


@router.put("/faqs/{faq_id}", response_model=FaqOutput)
async def update_faq(
    faq_id: str, faq_data: FaqWriteInput, service: FaqService = Depends(get_service)
):
    return await service.update(faq_id, faq_data)


@router.delete("/faqs/{faq_id}", response_model=DetailOutput)
async def delete_faq(faq_id: str, service: FaqService = Depends(get_service)):
    await service.delete(faq_id)
    return {"detail": "FAQを削除しました"}
