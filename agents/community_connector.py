import logging
from typing import Dict, List

from google import genai

from utils.llm import generate_text

logger = logging.getLogger(f"rarepath.{__name__}")


class CommunityConnectorAgent:
    """Agent that finds patient communities and support resources"""

    def __init__(self, client: genai.Client):
        self.client = client

    async def find_communities(self, conditions: List[Dict]) -> List[Dict]:
        """
        Find patient advocacy groups and support communities.

        A failure for one condition is logged and skipped; if every condition
        fails, the last error is raised so the orchestrator can report it.
        """

        if not conditions:
            return []

        top_conditions = sorted(
            conditions,
            key=lambda x: x.get('confidence', 0) if isinstance(x.get('confidence'), (int, float)) else 0,
            reverse=True
        )[:3]

        communities = []
        last_error = None

        for condition in top_conditions:
            condition_name = condition.get('name', '')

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

            try:
                resources = await generate_text(self.client, community_prompt, google_search=True)
                communities.append({'condition': condition_name, 'resources': resources})
            except Exception as e:
                logger.warning("Community search failed for %s: %s", condition_name, e)
                last_error = e

        if not communities and last_error is not None:
            raise last_error

        return communities
