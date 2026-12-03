import re
from typing import Dict, List
from urllib.parse import urlencode

import aiohttp

from config import Config
from models import ClinicalTrial, ResearchCenter
from utils.retry_utils import async_retry_with_backoff


def search_term(condition: str) -> str:
    """
    The plain condition name: the model often adds detail ClinicalTrials.gov
    cannot match, e.g. "Ehlers-Danlos Syndrome (Hypermobile Type / EDS-HT)"
    or "Joint Hypermobility Syndrome / Hypermobility Spectrum Disorders".
    """
    plain = re.sub(r"\s*\([^)]*\)", "", condition).split("/")[0]
    return plain.strip() or condition.strip()


class ClinicalTrialsTool:
    """Tool for searching ClinicalTrials.gov"""

    BASE_URL = "https://clinicaltrials.gov/api/v2/studies"
    TIMEOUT = aiohttp.ClientTimeout(total=10)

    @async_retry_with_backoff(max_retries=Config.MAX_RETRIES, initial_delay=Config.INITIAL_RETRY_DELAY)
    async def _get(self, params: Dict) -> Dict:
        async with aiohttp.ClientSession(timeout=self.TIMEOUT) as session:
            async with session.get(self.BASE_URL, params=params) as response:
                response.raise_for_status()
                return await response.json()

    async def search(self, condition: str, max_results: int = 10, location: str = "") -> List[ClinicalTrial]:
        """
        Search for recruiting clinical trials matching a condition

        Args:
            condition: Medical condition (e.g., "Ehlers-Danlos Syndrome")
            max_results: Maximum number of trials to return
            location: Only trials with a site matching this place (city, state or country)

        Returns:
            Recruiting trials

        Raises:
            aiohttp.ClientError: if ClinicalTrials.gov cannot be reached or returns an error
        """
        params = {
            'query.cond': search_term(condition),
            'filter.overallStatus': 'RECRUITING',
            'pageSize': max_results,
            'format': 'json'
        }
        if location:
            params['query.locn'] = location

        data = await self._get(params)

        trials = []
        for study in data.get('studies', []):
            protocol = study.get('protocolSection', {})
            identification = protocol.get('identificationModule', {})
            nct_id = identification.get('nctId', '')

            trials.append(ClinicalTrial(
                nct_id=nct_id,
                title=identification.get('briefTitle', ''),
                description=protocol.get('descriptionModule', {}).get('briefSummary', ''),
                status=protocol.get('statusModule', {}).get('overallStatus', ''),
                eligibility=protocol.get('eligibilityModule', {}).get('eligibilityCriteria', ''),
                locations=self._extract_locations(protocol.get('contactsLocationsModule', {})),
                url=f"https://clinicaltrials.gov/study/{nct_id}",
            ))

        return trials

    async def find_centers(self, condition: str, location: str, max_centers: int = 5) -> List[ResearchCenter]:
        """
        Hospitals and clinics near `location` that run or ran studies on the
        condition, in any status: places with hands-on experience of it.
        The whole country is searched ("Spain" for "Madrid, Spain"), and sites
        matching more parts of the location come first.
        """
        parts = [part.strip() for part in location.split(",") if part.strip()]
        data = await self._get({
            'query.cond': search_term(condition),
            'query.locn': parts[-1] if parts else location,
            'fields': 'protocolSection.identificationModule.nctId,protocolSection.contactsLocationsModule.locations',
            'pageSize': 50,
            'format': 'json',
        })
        wanted = {part.casefold() for part in parts}

        centers = {}
        for study in data.get('studies', []):
            protocol = study.get('protocolSection', {})
            nct_id = protocol.get('identificationModule', {}).get('nctId', '')
            for site in protocol.get('contactsLocationsModule', {}).get('locations', []):
                name = site.get('facility', '').strip()
                place = {site.get(key, '').casefold() for key in ('city', 'state', 'country')}
                score = len(wanted & place)
                if name and score and name.casefold() not in centers:
                    centers[name.casefold()] = (score, ResearchCenter(
                        name=name, city=site.get('city', ''), country=site.get('country', ''),
                        study_url=f"https://clinicaltrials.gov/study/{nct_id}"))
        ranked = sorted(centers.values(), key=lambda entry: -entry[0])  # stable: keeps API order on ties
        return [center for _, center in ranked[:max_centers]]

    @staticmethod
    def search_page_url(condition: str, location: str) -> str:
        """ClinicalTrials.gov search page listing every study site for the condition near location"""
        return f"https://clinicaltrials.gov/search?{urlencode({'cond': search_term(condition), 'locStr': location})}"

    def _extract_locations(self, contacts_module: Dict) -> List[str]:
        """Extract up to 5 trial locations from the contacts module"""
        locations = []
        for location in contacts_module.get('locations', []):
            city = location.get('city', '')
            state = location.get('state', '')
            country = location.get('country', '')
            if city or state:
                locations.append(", ".join(part for part in (city, state, country) if part))
        return locations[:5]
