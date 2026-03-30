"""
Agent 1 — RetrieverAgent
Searches PubMed, ArXiv, and Semantic Scholar for relevant papers
given a clinical PICO query.
"""

import os
import time
import requests
import xml.etree.ElementTree as ET
from typing import List, Dict, Optional
from dotenv import load_dotenv

load_dotenv()

NCBI_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
SEMANTIC_SCHOLAR_BASE = "https://api.semanticscholar.org/graph/v1"
ARXIV_BASE = "http://export.arxiv.org/api/query"


class RetrieverAgent:
    """
    Agent 1: Retrieves medical literature from multiple databases.

    Databases:
    - PubMed (via NCBI E-utilities)
    - Semantic Scholar (via public API)
    - ArXiv (for preprints / ML-health papers)
    """

    def __init__(self):
        self.ncbi_api_key = os.getenv("NCBI_API_KEY", "")
        self.ncbi_email = os.getenv("NCBI_EMAIL", "user@example.com")
        self.max_papers = int(os.getenv("MAX_PAPERS", 20))
        self.years_back = int(os.getenv("YEARS_BACK", 10))

    def run(self, query: str, progress_callback=None) -> List[Dict]:
        """
        Main entry point. Returns a unified list of paper dicts.
        Each paper: {id, title, abstract, source, year, authors, url}
        """
        papers = []

        if progress_callback:
            progress_callback("🔍 Agent 1: Searching PubMed...")
        pubmed_papers = self._search_pubmed(query)
        papers.extend(pubmed_papers)

        if progress_callback:
            progress_callback(f"✅ PubMed: {len(pubmed_papers)} papers found")
            progress_callback("🔍 Agent 1: Searching Semantic Scholar...")
        semscholar_papers = self._search_semantic_scholar(query)
        papers.extend(semscholar_papers)

        if progress_callback:
            progress_callback(f"✅ Semantic Scholar: {len(semscholar_papers)} papers found")
            progress_callback("🔍 Agent 1: Searching ArXiv (health/ML)...")
        arxiv_papers = self._search_arxiv(query)
        papers.extend(arxiv_papers)

        if progress_callback:
            progress_callback(f"✅ ArXiv: {len(arxiv_papers)} papers found")

        # Deduplicate by title similarity
        papers = self._deduplicate(papers)

        if progress_callback:
            progress_callback(f"📚 Total unique papers after dedup: {len(papers)}")

        return papers

    def _search_pubmed(self, query: str) -> List[Dict]:
        """Search PubMed using NCBI E-utilities."""
        try:
            # Step 1: esearch — get PMIDs
            search_params = {
                "db": "pubmed",
                "term": query + " [Title/Abstract]",
                "retmax": self.max_papers,
                "datetype": "pdat",
                "reldate": self.years_back * 365,
                "retmode": "json",
                "email": self.ncbi_email,
            }
            if self.ncbi_api_key:
                search_params["api_key"] = self.ncbi_api_key

            resp = requests.get(f"{NCBI_BASE}/esearch.fcgi", params=search_params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            pmids = data.get("esearchresult", {}).get("idlist", [])

            if not pmids:
                return []

            # Step 2: efetch — get abstracts
            time.sleep(0.5)  # Be polite to NCBI
            fetch_params = {
                "db": "pubmed",
                "id": ",".join(pmids),
                "rettype": "abstract",
                "retmode": "xml",
                "email": self.ncbi_email,
            }
            if self.ncbi_api_key:
                fetch_params["api_key"] = self.ncbi_api_key

            fetch_resp = requests.get(f"{NCBI_BASE}/efetch.fcgi", params=fetch_params, timeout=30)
            fetch_resp.raise_for_status()

            return self._parse_pubmed_xml(fetch_resp.text)

        except Exception as e:
            print(f"[RetrieverAgent] PubMed error: {e}")
            return self._pubmed_mock_fallback(query)

    def _parse_pubmed_xml(self, xml_text: str) -> List[Dict]:
        """Parse PubMed XML response into paper dicts."""
        papers = []
        try:
            root = ET.fromstring(xml_text)
            for article in root.findall(".//PubmedArticle"):
                try:
                    pmid = article.findtext(".//PMID", "")
                    title = article.findtext(".//ArticleTitle", "No title")
                    abstract_texts = article.findall(".//AbstractText")
                    abstract = " ".join(
                        (at.text or "") for at in abstract_texts if at.text
                    )
                    year_el = article.find(".//PubDate/Year")
                    year = year_el.text if year_el is not None else "N/A"
                    authors = []
                    for author in article.findall(".//Author")[:3]:
                        ln = author.findtext("LastName", "")
                        fn = author.findtext("ForeName", "")
                        if ln:
                            authors.append(f"{ln} {fn}".strip())

                    if abstract:  # Only include papers with abstracts
                        papers.append({
                            "id": f"pmid_{pmid}",
                            "title": title,
                            "abstract": abstract,
                            "source": "PubMed",
                            "year": year,
                            "authors": authors,
                            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                        })
                except Exception:
                    continue
        except ET.ParseError as e:
            print(f"[RetrieverAgent] XML parse error: {e}")
        return papers

    def _search_semantic_scholar(self, query: str) -> List[Dict]:
        """Search Semantic Scholar public API."""
        try:
            params = {
                "query": query,
                "limit": 10,
                "fields": "title,abstract,year,authors,externalIds,url",
                "publicationTypes": "JournalArticle,ClinicalTrial,Review",
            }
            resp = requests.get(
                f"{SEMANTIC_SCHOLAR_BASE}/paper/search",
                params=params,
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            papers = []
            for item in data.get("data", []):
                abstract = item.get("abstract") or ""
                if not abstract:
                    continue
                papers.append({
                    "id": f"ss_{item.get('paperId', '')}",
                    "title": item.get("title", ""),
                    "abstract": abstract,
                    "source": "SemanticScholar",
                    "year": str(item.get("year", "N/A")),
                    "authors": [a["name"] for a in (item.get("authors") or [])[:3]],
                    "url": item.get("url", ""),
                })
            return papers
        except Exception as e:
            print(f"[RetrieverAgent] Semantic Scholar error: {e}")
            return []

    def _search_arxiv(self, query: str) -> List[Dict]:
        """Search ArXiv for health/ML preprints."""
        try:
            params = {
                "search_query": f"all:{query} AND (cat:cs.AI OR cat:q-bio)",
                "start": 0,
                "max_results": 5,
                "sortBy": "relevance",
            }
            resp = requests.get(ARXIV_BASE, params=params, timeout=15)
            resp.raise_for_status()

            ns = {"atom": "http://www.w3.org/2005/Atom"}
            root = ET.fromstring(resp.text)
            papers = []
            for entry in root.findall("atom:entry", ns):
                title = (entry.findtext("atom:title", "", ns) or "").strip()
                abstract = (entry.findtext("atom:summary", "", ns) or "").strip()
                if not abstract:
                    continue
                year = ""
                pub = entry.findtext("atom:published", "", ns)
                if pub:
                    year = pub[:4]
                authors = [
                    a.findtext("atom:name", "", ns)
                    for a in entry.findall("atom:author", ns)[:3]
                ]
                url = entry.findtext("atom:id", "", ns)
                papers.append({
                    "id": f"arxiv_{url.split('/')[-1]}",
                    "title": title,
                    "abstract": abstract,
                    "source": "ArXiv",
                    "year": year,
                    "authors": authors,
                    "url": url,
                })
            return papers
        except Exception as e:
            print(f"[RetrieverAgent] ArXiv error: {e}")
            return []

    def _deduplicate(self, papers: List[Dict]) -> List[Dict]:
        """Remove near-duplicate papers by title."""
        seen_titles = set()
        unique = []
        for p in papers:
            normalized = p["title"].lower().strip()[:60]
            if normalized not in seen_titles:
                seen_titles.add(normalized)
                unique.append(p)
        return unique

    def _pubmed_mock_fallback(self, query: str) -> List[Dict]:
        """Returns mock data when PubMed is unreachable (for demo/testing)."""
        return [
            {
                "id": "pmid_mock_001",
                "title": f"[MOCK] Systematic review of interventions for: {query[:50]}",
                "abstract": (
                    "This is a mock abstract for testing purposes. "
                    "In a real run, this would contain the actual PubMed abstract. "
                    "Population: Adults with the condition of interest. "
                    "Intervention: Standard pharmacological treatment. "
                    "Comparison: Placebo-controlled randomized trial. "
                    "Outcome: Primary endpoint was reduction in symptom severity at 12 weeks. "
                    "Results showed statistically significant improvement (p<0.001, n=450)."
                ),
                "source": "PubMed (mock)",
                "year": "2023",
                "authors": ["Smith J", "Doe A", "Johnson M"],
                "url": "https://pubmed.ncbi.nlm.nih.gov/",
            }
        ]
