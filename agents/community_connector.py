import logging
from typing import List

from google import genai

from models import CommunityResources, Condition
from utils.llm import generate_grounded

logger = logging.getLogger(f"rarepath.{__name__}")


class CommunityConnectorAgent:
    """Agent that finds patient communities and support resources"""

    def __init__(self, client: genai.Client):
        self.client = client

    async def find_communities(self, conditions: List[Condition]) -> List[CommunityResources]:
        """
        Find patient advocacy groups and support communities.

        A failure for one condition is logged and skipped; if every condition
        fails, the last error is raised so the orchestrator can report it.
        """

        top_conditions = sorted(conditions, key=lambda c: c.confidence, reverse=True)[:3]
        communities = []
        last_error = None

        for condition in top_conditions:
            community_prompt = f"""Find patient support communities and resources for people with {condition.name}.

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

            try:
                resources, sources = await generate_grounded(self.client, community_prompt)
                communities.append(CommunityResources(condition=condition.name, resources=resources, sources=sources))
            except Exception as e:
                logger.warning("Community search failed for %s: %s", condition.name, e)
                last_error = e

        if not communities and last_error is not None:
            raise last_error

        return communities
