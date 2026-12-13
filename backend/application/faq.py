"""FAQ access policy, validation, search and optimistic updates."""

import logging
import re
from dataclasses import dataclass
from typing import Protocol

from backend.application.errors import PortalError
from backend.application.identity import required_roles
from backend.application.ports import MemberDirectory
from backend.application.schemas import FaqOutput, FaqWriteInput
from backend.domain.models.session import SessionData
from backend.domain.services.ticket_policy import ROLE_ADMIN, ROLE_SALES, ROLE_SUPPORT

logger = logging.getLogger(__name__)


class FaqRepository(Protocol):
    async def all(self) -> list[FaqOutput]: ...
    async def get(self, faq_id: str) -> FaqOutput | None: ...
    async def create(self, question: str, answer: str) -> FaqOutput: ...
    async def update(self, faq_id: str, question: str, answer: str, version: int) -> FaqOutput: ...
    async def delete(self, faq_id: str) -> None: ...


def _validate_id(faq_id: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", faq_id):
        raise PortalError(404, "FAQが見つかりません")


def _validated_faq_fields(question: str, answer: str) -> tuple[str, str]:
    normalized_question = question.strip()
    normalized_answer = answer.strip()
    if not normalized_question or not normalized_answer:
        raise PortalError(status_code=422, detail="質問と回答は必須です")
    if "\n" in normalized_question or "\r" in normalized_question:
        raise PortalError(status_code=422, detail="質問に改行は使用できません")
    if len(normalized_question) > 200:
        raise PortalError(status_code=422, detail="質問は200文字以内で入力してください")
    return normalized_question, normalized_answer


@dataclass
class FaqService:
    session: SessionData
    members: MemberDirectory
    repository: FaqRepository

    async def _authorize(self, *, write: bool = False) -> None:
        if self.session.is_admin:
            return
        roles = await required_roles(self.members, self.session.redmine_user_id)
        if roles.intersection({ROLE_SUPPORT, ROLE_ADMIN}):
            return
        if write:
            raise PortalError(403, "FAQの編集権限がありません")
        if ROLE_SALES not in roles:
            raise PortalError(403, "FAQの閲覧権限がありません")

    async def search(self, q: str, limit: int, offset: int) -> dict:
        await self._authorize()
        if limit < 1 or limit > 100 or offset < 0:
            raise PortalError(422, "ページネーション指定が不正です")
        query = q.strip().casefold()
        faqs = [
            faq for faq in await self.repository.all()
            if query in faq.question.casefold() or query in faq.answer.casefold()
        ]
        faqs.sort(key=lambda faq: (faq.updated_on, faq.question), reverse=True)
        items = faqs[offset : offset + limit]
        return {
            "faqs": items,
            "pagination": {
                "limit": limit,
                "offset": offset,
                "total_count": len(faqs),
                "has_more": offset + len(items) < len(faqs),
            },
        }

    async def get(self, faq_id: str) -> FaqOutput:
        await self._authorize()
        _validate_id(faq_id)
        faq = await self.repository.get(faq_id)
        if faq is None:
            raise PortalError(404, "FAQが見つかりません")
        return faq

    async def create(self, data: FaqWriteInput) -> FaqOutput:
        await self._authorize(write=True)
        question, answer = _validated_faq_fields(data.question, data.answer)
        faq = await self.repository.create(question, answer)
        logger.info("Created FAQ %s", faq.id)
        return faq

    async def update(self, faq_id: str, data: FaqWriteInput) -> FaqOutput:
        await self._authorize(write=True)
        question, answer = _validated_faq_fields(data.question, data.answer)
        if data.version is None or data.version < 1:
            raise PortalError(422, "FAQのバージョンが必要です")
        _validate_id(faq_id)
        faq = await self.repository.update(faq_id, question, answer, data.version)
        logger.info("Updated FAQ %s", faq_id)
        return faq

    async def delete(self, faq_id: str) -> None:
        await self._authorize(write=True)
        _validate_id(faq_id)
        await self.repository.delete(faq_id)
        logger.info("Deleted FAQ %s", faq_id)
