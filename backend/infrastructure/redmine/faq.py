"""Store FAQs as versioned Redmine Wiki pages."""

import asyncio
import logging
import re
import uuid
from urllib.parse import quote

import httpx

from backend.application.errors import PortalError
from backend.application.schemas import FaqOutput

logger = logging.getLogger(__name__)
FAQ_PAGE_PREFIX = "FAQ_"
FAQ_TEXT_PATTERN = re.compile(r"\AQ: (?P<question>[^\r\n]+)\r?\n\r?\nA:\r?\n(?P<answer>[\s\S]*)\Z")


def _parse_faq_page(page: dict) -> FaqOutput | None:
    title = str(page.get("title", ""))
    if not title.startswith(FAQ_PAGE_PREFIX):
        return None
    match = FAQ_TEXT_PATTERN.match(str(page.get("text", "")))
    if match is None:
        logger.warning("Ignoring malformed FAQ wiki page %s", title)
        return None
    author = page.get("author")
    return FaqOutput(
        id=title.removeprefix(FAQ_PAGE_PREFIX),
        question=match.group("question").strip(),
        answer=match.group("answer").strip(),
        version=int(page.get("version", 1)),
        author=(author.get("name") or "") if isinstance(author, dict) else "",
        created_on=page.get("created_on") or "",
        updated_on=page.get("updated_on") or "",
    )


class WikiFaqs:
    def __init__(self, client: httpx.AsyncClient, project_id: str):
        self.client = client
        self.root = f"/projects/{quote(project_id, safe='')}/wiki"

    def _path(self, faq_id: str) -> str:
        return f"{self.root}/{FAQ_PAGE_PREFIX}{quote(faq_id, safe='')}.json"

    async def all(self) -> list[FaqOutput]:
        response = await self.client.get(f"{self.root}/index.json")
        if response.status_code != 200:
            raise PortalError(503, "FAQ一覧を取得できませんでした")
        titles = [str(page.get("title", "")) for page in response.json().get("wiki_pages", [])]
        pages = await asyncio.gather(*(
            self.get(title.removeprefix(FAQ_PAGE_PREFIX))
            for title in titles if title.startswith(FAQ_PAGE_PREFIX)
        ))
        return [page for page in pages if page is not None]

    async def get(self, faq_id: str) -> FaqOutput | None:
        response = await self.client.get(self._path(faq_id))
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise PortalError(503, "FAQを取得できませんでした")
        page = response.json().get("wiki_page")
        return _parse_faq_page(page) if page else None

    async def create(self, question: str, answer: str) -> FaqOutput:
        return await self._save(uuid.uuid4().hex, question, answer, None)

    async def update(self, faq_id: str, question: str, answer: str, version: int) -> FaqOutput:
        return await self._save(faq_id, question, answer, version)

    async def _save(
        self, faq_id: str, question: str, answer: str, version: int | None
    ) -> FaqOutput:
        page: dict[str, str | int] = {"text": f"Q: {question}\n\nA:\n{answer}"}
        if version is not None:
            page["version"] = version
        response = await self.client.put(self._path(faq_id), json={"wiki_page": page})
        if version is not None:
            if response.status_code == 404:
                raise PortalError(404, "FAQが見つかりません")
            if response.status_code == 409:
                raise PortalError(409, "FAQが他のユーザーに更新されています")
        if response.status_code != 204 and not (version is None and response.status_code == 201):
            raise PortalError(response.status_code, response.text)
        faq = await self.get(faq_id)
        if faq is None:
            action = "作成" if version is None else "更新"
            raise PortalError(503, f"{action}したFAQを取得できませんでした")
        return faq

    async def delete(self, faq_id: str) -> None:
        response = await self.client.delete(self._path(faq_id))
        if response.status_code == 404:
            raise PortalError(404, "FAQが見つかりません")
        if response.status_code != 204:
            raise PortalError(response.status_code, response.text)
