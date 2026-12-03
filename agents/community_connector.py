import logging
from urllib.parse import urlparse
from typing import Awaitable, Callable, Iterable, List, Set

from google import genai

from models import CommunityResources, Condition, OrganizationList
from utils.gather import gather_partial
from utils.links import reachable
from utils.llm import generate_structured

logger = logging.getLogger("rarepath.community_connector")

LinkChecker = Callable[[Iterable[str]], Awaitable[Set[str]]]


class CommunityConnectorAgent:
    """
    Patient organizations suggested by Gemini from what it knows. The model
    sometimes invents organizations, so only those whose website exists are kept.
    """

    MAX_ORGANIZATIONS = 5

    def __init__(self, client: genai.Client, link_checker: LinkChecker = reachable):
        self.client = client
        self.link_checker = link_checker

    async def find_communities(self, conditions: List[Condition], location: str = "") -> List[CommunityResources]:
        """
        Conditions are handled concurrently. A failure for one condition is
        logged and skipped; if every condition fails, the error is raised so
        the orchestrator can report it.
        """
        top_conditions = sorted(conditions, key=lambda c: c.confidence, reverse=True)[:3]
        names = list(dict.fromkeys(c.name for c in top_conditions))
        found = await gather_partial((self._find_for(name, location) for name in names), "Community search")
        return _without_repeats(found)

    async def _find_for(self, condition_name: str, location: str) -> CommunityResources:
        region = f", preferring ones that serve patients in {location}, plus the main international ones" if location else ""
        prompt = f"""List up to {self.MAX_ORGANIZATIONS} patient organizations or support groups for people with {condition_name}{region}.

Only include organizations you are confident exist, each with its official homepage URL
and one sentence on what it offers patients."""
        suggested = (await generate_structured(self.client, prompt, OrganizationList)).organizations
        alive = await self.link_checker(org.url for org in suggested)

        verified = [org for org in suggested if org.url in alive][:self.MAX_ORGANIZATIONS]
        dropped = [org.name for org in suggested if org.url not in alive]
        if dropped:
            logger.info(f"Dropped organizations with unreachable websites for {condition_name}: {dropped}")
        return CommunityResources(condition=condition_name, organizations=verified)


def _site(url: str) -> str:
    host = urlparse(url).netloc.casefold()
    return host.removeprefix("www.")


def _without_repeats(found: List[CommunityResources]) -> List[CommunityResources]:
    """Each organization listed once, under the most likely condition"""
    seen = set()
    result = []
    for community in found:
        organizations = [org for org in community.organizations if _site(org.url) not in seen]
        seen.update(_site(org.url) for org in organizations)
        if organizations:
            result.append(community.model_copy(update={'organizations': organizations}))
    return result
