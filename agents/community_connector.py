from typing import List

from google import genai

from models import CommunityResources, Condition
from utils.gather import gather_partial
from utils.llm import generate_grounded


class CommunityConnectorAgent:
    """Agent that finds patient communities and support resources"""

    def __init__(self, client: genai.Client):
        self.client = client

    async def find_communities(self, conditions: List[Condition]) -> List[CommunityResources]:
        """
        Find patient advocacy groups and support communities.

        Conditions are searched concurrently. A failure for one condition is
        logged and skipped; if every condition fails, the error is raised so
        the orchestrator can report it.
        """
        top_conditions = sorted(conditions, key=lambda c: c.confidence, reverse=True)[:3]
        names = list(dict.fromkeys(c.name for c in top_conditions))
        return await gather_partial((self._find_for(name) for name in names), "Community search")

    async def _find_for(self, condition_name: str) -> CommunityResources:
        community_prompt = f"""Find patient support communities and resources for people with {condition_name}.

Look for:
1. Official patient advocacy organizations (e.g., foundations, associations)
2. Online support groups (Reddit, Facebook groups)
3. Educational resources and websites
4. Patient conferences or events
5. Peer support networks

Provide:
- Organization/community name
- Type (advocacy group, online forum, etc.)
- URL (if available)
- Brief description
- Why it's helpful

Return top 5 resources."""

        resources, sources = await generate_grounded(self.client, community_prompt)
        return CommunityResources(condition=condition_name, resources=resources, sources=sources)
