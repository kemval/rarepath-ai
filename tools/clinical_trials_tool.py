from typing import Dict, List

import requests

from models import ClinicalTrial


class ClinicalTrialsTool:
    """Tool for searching ClinicalTrials.gov"""

    BASE_URL = "https://clinicaltrials.gov/api/v2/studies"

    def search(self, condition: str, max_results: int = 10, location: str = "") -> List[ClinicalTrial]:
        """
        Search for recruiting clinical trials matching a condition

        Args:
            condition: Medical condition (e.g., "Ehlers-Danlos Syndrome")
            max_results: Maximum number of trials to return
            location: Only trials with a site matching this place (city, state or country)

        Returns:
            Recruiting trials

        Raises:
            requests.RequestException: if ClinicalTrials.gov cannot be reached or returns an error
        """
        params = {
            'query.cond': condition,
            'filter.overallStatus': 'RECRUITING',
            'pageSize': max_results,
            'format': 'json'
        }
        if location:
            params['query.locn'] = location

        response = requests.get(self.BASE_URL, params=params, timeout=10)
        response.raise_for_status()

        trials = []
        for study in response.json().get('studies', []):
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
