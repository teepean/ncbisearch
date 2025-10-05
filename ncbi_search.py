#!/usr/bin/env python3
"""
NCBI E-utilities Search Assistant
Search NCBI Entrez databases including PubMed, Nuccore, Protein, Gene, SRA, BioProject, and more.
"""

import argparse
import requests
import sys
import json
import sqlite3
import time
import xml.etree.ElementTree as ET
from typing import Optional, Set, List, Dict
from datetime import datetime
from urllib.parse import quote_plus


class NCBIDatabase:
    """Database for tracking seen NCBI records"""

    def __init__(self, db_path: str = 'ncbi_records.db'):
        """Initialize database connection"""
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path)
        self._create_tables()

    def _create_tables(self):
        """Create database tables if they don't exist"""
        cursor = self.conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS seen_records (
                uid TEXT,
                database TEXT NOT NULL,
                first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                metadata TEXT,
                PRIMARY KEY (uid, database)
            )
        ''')
        self.conn.commit()

    def add_uids(self, uids: list, database: str, metadata: dict = None):
        """Add UIDs to the database"""
        cursor = self.conn.cursor()
        metadata_json = json.dumps(metadata) if metadata else None
        for uid in uids:
            cursor.execute('''
                INSERT OR IGNORE INTO seen_records (uid, database, metadata)
                VALUES (?, ?, ?)
            ''', (str(uid), database, metadata_json))
        self.conn.commit()

    def get_seen_uids(self, database: Optional[str] = None) -> Set[str]:
        """Get all seen UIDs, optionally filtered by database"""
        cursor = self.conn.cursor()
        if database:
            cursor.execute('SELECT uid FROM seen_records WHERE database = ?', (database,))
        else:
            cursor.execute('SELECT uid FROM seen_records')
        return {row[0] for row in cursor.fetchall()}

    def get_stats(self) -> dict:
        """Get database statistics"""
        cursor = self.conn.cursor()
        cursor.execute('SELECT database, COUNT(*) FROM seen_records GROUP BY database')
        stats = dict(cursor.fetchall())
        cursor.execute('SELECT COUNT(*) FROM seen_records')
        stats['total'] = cursor.fetchone()[0]
        return stats

    def close(self):
        """Close database connection"""
        self.conn.close()


class NCBISearch:
    """Search assistant for NCBI E-utilities"""

    BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

    # Common NCBI databases
    DATABASES = [
        'pubmed', 'pmc', 'nuccore', 'protein', 'gene', 'genome',
        'sra', 'bioproject', 'biosample', 'biosystems',
        'assembly', 'gds', 'clinvar', 'snp', 'dbvar',
        'gap', 'gtr', 'taxonomy', 'books', 'mesh',
        'omim', 'popset', 'probe', 'proteinclusters',
        'pcassay', 'pccompound', 'pcsubstance', 'seqannot',
        'structure', 'unigene'
    ]

    def __init__(self, database: str = 'pubmed', retmax: int = 100,
                 email: str = None, api_key: str = None, tool: str = 'ncbi_search_tool'):
        """
        Initialize NCBI Search

        Args:
            database: NCBI database to search (default: pubmed)
            retmax: Maximum number of results to return per request (default: 100, max 10000)
            email: Email address for NCBI to contact you (recommended)
            api_key: NCBI API key for higher rate limits (optional)
            tool: Name of your application (default: ncbi_search_tool)
        """
        if database not in self.DATABASES:
            print(f"Warning: '{database}' not in common databases list. Proceeding anyway.", file=sys.stderr)

        self.database = database
        self.retmax = min(retmax, 10000)  # NCBI limit
        self.email = email
        self.api_key = api_key
        self.tool = tool

        # Rate limiting: 3 requests/sec without API key, 10 requests/sec with API key
        self.rate_limit = 0.34 if not api_key else 0.11  # seconds between requests
        self.last_request_time = 0

    def _rate_limit(self):
        """Enforce rate limiting"""
        current_time = time.time()
        time_since_last = current_time - self.last_request_time
        if time_since_last < self.rate_limit:
            time.sleep(self.rate_limit - time_since_last)
        self.last_request_time = time.time()

    def _build_params(self, **kwargs) -> dict:
        """Build common parameters for all requests"""
        params = {}
        if self.email:
            params['email'] = self.email
        if self.tool:
            params['tool'] = self.tool
        if self.api_key:
            params['api_key'] = self.api_key
        params.update(kwargs)
        return params

    def search(self, term: str, retstart: int = 0, sort: str = None,
               datetype: str = None, mindate: str = None, maxdate: str = None,
               retmode: str = 'json') -> Dict:
        """
        Search NCBI database using ESearch

        Args:
            term: Search query (e.g., 'cancer AND therapy')
            retstart: Starting index for results (default: 0)
            sort: Sort order - varies by database (e.g., 'pub_date' for PubMed)
            datetype: Type of date to use for filtering (e.g., 'pdat' for publication date)
            mindate: Minimum date (YYYY/MM/DD or YYYY)
            maxdate: Maximum date (YYYY/MM/DD or YYYY)
            retmode: Return mode - 'json' or 'xml' (default: json)

        Returns:
            Dictionary with search results including UIDs
        """
        self._rate_limit()

        endpoint = f"{self.BASE_URL}/esearch.fcgi"

        params = self._build_params(
            db=self.database,
            term=term,
            retmax=self.retmax,
            retstart=retstart,
            retmode=retmode
        )

        if sort:
            params['sort'] = sort
        if datetype:
            params['datetype'] = datetype
        if mindate:
            params['mindate'] = mindate
        if maxdate:
            params['maxdate'] = maxdate

        try:
            response = requests.get(endpoint, params=params)
            response.raise_for_status()

            if retmode == 'json':
                return response.json()
            else:
                return {'xml': response.text}
        except requests.exceptions.RequestException as e:
            return {'error': str(e)}

    def search_all(self, term: str, max_results: int = 0, **kwargs) -> List[str]:
        """
        Search and retrieve all UIDs matching query (handles pagination)

        Args:
            term: Search query
            max_results: Maximum total results (0 = all results)
            **kwargs: Additional arguments passed to search()

        Returns:
            List of all UIDs
        """
        all_uids = []
        retstart = 0

        # First search to get count
        result = self.search(term, retstart=0, **kwargs)

        if 'error' in result:
            print(f"Error: {result['error']}", file=sys.stderr)
            return all_uids

        if 'esearchresult' not in result:
            print("Error: Unexpected response format", file=sys.stderr)
            return all_uids

        total_count = int(result['esearchresult'].get('count', 0))
        print(f"# Found {total_count} total results", file=sys.stderr)

        if max_results > 0:
            total_count = min(total_count, max_results)

        # Collect UIDs with pagination
        while retstart < total_count:
            if retstart > 0:
                result = self.search(term, retstart=retstart, **kwargs)
                if 'error' in result or 'esearchresult' not in result:
                    break

            uids = result['esearchresult'].get('idlist', [])
            all_uids.extend(uids)

            retstart += self.retmax
            print(f"# Retrieved {len(all_uids)}/{total_count} UIDs", file=sys.stderr)

        return all_uids

    def fetch(self, uids: List[str], rettype: str = 'abstract',
              retmode: str = 'text') -> str:
        """
        Fetch records using EFetch

        Args:
            uids: List of UIDs to fetch
            rettype: Return type (varies by database - e.g., 'abstract', 'fasta', 'gb')
            retmode: Return mode - 'text', 'xml', 'json' (depends on database)

        Returns:
            Fetched records as string
        """
        self._rate_limit()

        endpoint = f"{self.BASE_URL}/efetch.fcgi"

        # Join UIDs with comma
        id_param = ','.join(str(uid) for uid in uids)

        params = self._build_params(
            db=self.database,
            id=id_param,
            rettype=rettype,
            retmode=retmode
        )

        try:
            response = requests.get(endpoint, params=params)
            response.raise_for_status()
            return response.text
        except requests.exceptions.RequestException as e:
            return f"Error: {e}"

    def summary(self, uids: List[str], retmode: str = 'json') -> Dict:
        """
        Get document summaries using ESummary

        Args:
            uids: List of UIDs
            retmode: Return mode - 'json' or 'xml' (default: json)

        Returns:
            Summary information as dictionary
        """
        self._rate_limit()

        endpoint = f"{self.BASE_URL}/esummary.fcgi"

        id_param = ','.join(str(uid) for uid in uids)

        params = self._build_params(
            db=self.database,
            id=id_param,
            retmode=retmode
        )

        try:
            response = requests.get(endpoint, params=params)
            response.raise_for_status()

            if retmode == 'json':
                return response.json()
            else:
                return {'xml': response.text}
        except requests.exceptions.RequestException as e:
            return {'error': str(e)}

    def count(self, term: str) -> int:
        """
        Get count of results matching query

        Args:
            term: Search query

        Returns:
            Count of matching results
        """
        result = self.search(term, retmax=0)
        if 'esearchresult' in result:
            return int(result['esearchresult'].get('count', 0))
        return 0

    def info(self, retmode: str = 'json') -> Dict:
        """
        Get database information using EInfo

        Args:
            retmode: Return mode - 'json' or 'xml' (default: json)

        Returns:
            Database information
        """
        self._rate_limit()

        endpoint = f"{self.BASE_URL}/einfo.fcgi"

        params = self._build_params(
            db=self.database,
            retmode=retmode
        )

        try:
            response = requests.get(endpoint, params=params)
            response.raise_for_status()

            if retmode == 'json':
                return response.json()
            else:
                return {'xml': response.text}
        except requests.exceptions.RequestException as e:
            return {'error': str(e)}

    def list_databases(self) -> List[str]:
        """
        List all available NCBI databases

        Returns:
            List of database names
        """
        self._rate_limit()

        endpoint = f"{self.BASE_URL}/einfo.fcgi"

        params = self._build_params(retmode='json')

        try:
            response = requests.get(endpoint, params=params)
            response.raise_for_status()
            result = response.json()
            if 'einforesult' in result and 'dblist' in result['einforesult']:
                return result['einforesult']['dblist']
            return []
        except requests.exceptions.RequestException as e:
            print(f"Error: {e}", file=sys.stderr)
            return []


def format_summaries(summaries: Dict, format_type: str = 'full', 
                    custom_fields: List[str] = None, database: str = 'pubmed') -> str:
    """
    Format summaries for output
    
    Args:
        summaries: Dictionary of summaries from ESummary
        format_type: 'full', 'compact', or 'custom'
        custom_fields: List of fields to include (for custom format)
        database: Database name (for determining default compact fields)
    
    Returns:
        Formatted string
    """
    # Define compact fields for different databases
    COMPACT_FIELDS = {
        'bioproject': ['registration_date', 'project_name', 'project_title', 
                      'project_description', 'organism_name', 'project_acc'],
        'pubmed': ['pubdate', 'title', 'authors', 'source', 'pmid'],
        'nuccore': ['caption', 'title', 'organism', 'strain', 'createdate'],
        'protein': ['caption', 'title', 'organism', 'strain', 'createdate'],
        'sra': ['run', 'expxml', 'runs'],
        'biosample': ['accession', 'title', 'organism', 'sampledata'],
        'default': ['uid', 'title', 'caption']
    }
    
    if format_type == 'full':
        return json.dumps(summaries, indent=2)
    
    # Determine which fields to include
    if format_type == 'custom' and custom_fields:
        fields_to_include = custom_fields
    else:
        fields_to_include = COMPACT_FIELDS.get(database, COMPACT_FIELDS['default'])
    
    # Extract and format compact summaries
    output_lines = []
    
    # Handle the summaries structure
    if 'result' in summaries:
        # Get UIDs list (skip 'uids' key if present)
        uid_list = summaries['result'].get('uids', [])
        
        for uid in uid_list:
            if uid == 'uids':
                continue
            
            record = summaries['result'].get(str(uid), {})
            if not record:
                continue
            
            # Build compact record
            compact_record = {}
            for field in fields_to_include:
                if field in record:
                    compact_record[field] = record[field]
            
            # Format as single-line JSON
            output_lines.append(json.dumps(compact_record, ensure_ascii=False))
    
    return '\n'.join(output_lines)


def format_output(uids: List[str], format_type: str = 'list') -> str:
    """
    Format UIDs for output

    Args:
        uids: List of UIDs
        format_type: 'list', 'json', or 'tsv'

    Returns:
        Formatted string
    """
    if format_type == 'json':
        return json.dumps(uids, indent=2)
    elif format_type == 'tsv':
        return '\n'.join(uids)
    else:  # list format (one per line)
        return '\n'.join(uids)


def write_output(content: str, output_file: Optional[str] = None):
    """
    Write content to file or stdout

    Args:
        content: Content to write
        output_file: Output file path (if None, writes to stdout)
    """
    if output_file:
        try:
            with open(output_file, 'w', encoding='utf-8') as f:
                f.write(content)
            print(f"# Results written to: {output_file}", file=sys.stderr)
        except IOError as e:
            print(f"Error writing to file {output_file}: {e}", file=sys.stderr)
            sys.exit(1)
    else:
        print(content)


def main():
    """Command-line interface for NCBI Search"""
    parser = argparse.ArgumentParser(
        description='NCBI E-utilities Search Assistant - Search NCBI Entrez databases',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Search PubMed for recent COVID articles
  %(prog)s -d pubmed -q "COVID-19[Title] AND 2024[PDAT]" -l 20

  # Search with API key for faster access
  %(prog)s -d pubmed -q "cancer therapy" -k YOUR_API_KEY -e your@email.com

  # Get nucleotide sequences
  %(prog)s -d nuccore -q "Homo sapiens[Organism] AND mitochondrion[Title]" -l 50

  # Search BioProject database
  %(prog)s -d bioproject -q "microbiome AND human" -l 100

  # Search multiple databases at once
  %(prog)s -d bioproject,sra -q "ancient DNA" -l 50 --fetch-summaries --summary-format compact

  # Search multiple databases with custom fields
  %(prog)s -d bioproject,biosample -q "microbiome" --fetch-summaries --summary-format custom \
    --summary-fields "project_acc,organism_name,title"

  # Get all results (with pagination)
  %(prog)s -d sra -q "ancient DNA" -l 0

  # Count results without fetching
  %(prog)s -d pubmed -q "CRISPR" --count

  # Search and save UIDs to file
  %(prog)s -d pubmed -q "machine learning AND genomics" -l 100 -O pubmed_ids.txt

  # Fetch summaries for UIDs (compact format)
  %(prog)s -d pubmed -q "alphafold" -l 10 --fetch-summaries --summary-format compact

  # Fetch BioProject summaries with custom fields
  %(prog)s -d bioproject -q "ancient DNA" --fetch-summaries --summary-format custom \
    --summary-fields "project_acc,registration_date,project_title,organism_name"

  # Search with date range (PubMed publication dates)
  %(prog)s -d pubmed -q "climate change" --mindate 2023/01/01 --maxdate 2024/12/31

  # Search from terms file
  %(prog)s -d pubmed -t search_terms.txt -l 0 -O all_results.txt

  # Track new results with database
  %(prog)s -d sra -q "ancient metagenome" --new-only --add-to-db

  # Show database statistics
  %(prog)s --db-stats

  # List all available NCBI databases
  %(prog)s --list-databases

  # Get information about a database
  %(prog)s -d pubmed --db-info
        """
    )

    parser.add_argument('-d', '--database', type=str, default='pubmed',
                       help='NCBI database(s) to search (comma-separated for multiple, default: pubmed)')

    parser.add_argument('-q', '--query', type=str,
                       help='Search query (e.g., "cancer AND therapy")')

    parser.add_argument('-t', '--terms-file', type=str,
                       help='File with search terms (one per line). Creates OR query')

    parser.add_argument('-l', '--limit', type=int, default=100,
                       help='Maximum number of results (default: 100, use 0 for all)')

    parser.add_argument('-e', '--email', type=str,
                       help='Email address (recommended by NCBI)')

    parser.add_argument('-k', '--api-key', type=str,
                       help='NCBI API key for higher rate limits (10 req/sec vs 3 req/sec)')

    parser.add_argument('--tool', type=str, default='ncbi_search_tool',
                       help='Tool name (default: ncbi_search_tool)')

    parser.add_argument('-s', '--sort', type=str,
                       help='Sort order (e.g., pub_date for PubMed)')

    parser.add_argument('--datetype', type=str,
                       help='Date type for filtering (e.g., pdat for publication date)')

    parser.add_argument('--mindate', type=str,
                       help='Minimum date (YYYY/MM/DD or YYYY)')

    parser.add_argument('--maxdate', type=str,
                       help='Maximum date (YYYY/MM/DD or YYYY)')

    parser.add_argument('-o', '--format', choices=['list', 'json', 'tsv'],
                       default='list', help='Output format (default: list)')

    parser.add_argument('-O', '--output', type=str,
                       help='Output file path (if not specified, prints to stdout)')

    parser.add_argument('--count', action='store_true',
                       help='Get count of matching results only')

    parser.add_argument('--fetch-summaries', action='store_true',
                       help='Fetch document summaries instead of just UIDs')

    parser.add_argument('--summary-format', choices=['full', 'compact', 'custom'],
                       default='full', 
                       help='Summary output format: full (all fields), compact (key fields only), custom (specify fields)')

    parser.add_argument('--summary-fields', type=str,
                       help='Comma-separated list of fields to include in custom summary format')

    parser.add_argument('--fetch-records', type=str,
                       help='Fetch full records with specified return type (e.g., abstract, fasta, gb)')

    parser.add_argument('--retmode', type=str, default='text',
                       help='Return mode for fetch (default: text)')

    parser.add_argument('--list-databases', action='store_true',
                       help='List all available NCBI databases')

    parser.add_argument('--db-info', action='store_true',
                       help='Get information about the specified database')

    parser.add_argument('--db', type=str, default='ncbi_records.db',
                       help='Path to SQLite database for tracking seen records (default: ncbi_records.db)')

    parser.add_argument('--new-only', action='store_true',
                       help='Show only new results not in database')

    parser.add_argument('--add-to-db', action='store_true',
                       help='Add results to database after searching')

    parser.add_argument('--db-stats', action='store_true',
                       help='Show database statistics and exit')

    args = parser.parse_args()

    # Parse database list (can be comma-separated)
    databases = [db.strip() for db in args.database.split(',')]
    
    # Validate databases
    for db in databases:
        if db not in NCBISearch.DATABASES:
            print(f"Warning: '{db}' not in common databases list. Proceeding anyway.", file=sys.stderr)

    # Initialize tracking database if needed
    db = None
    if args.db_stats or args.new_only or args.add_to_db:
        db = NCBIDatabase(args.db)

    # Show database stats if requested
    if args.db_stats:
        stats = db.get_stats()
        output = "Database Statistics:\n"
        output += f"Total records: {stats.get('total', 0)}\n"
        output += "\nBy NCBI database:\n"
        for database, count in sorted(stats.items()):
            if database != 'total':
                output += f"  {database}: {count}\n"
        write_output(output.rstrip(), args.output)
        db.close()
        return

    # List all databases if requested
    if args.list_databases:
        # Use first database or create temporary instance
        ncbi = NCBISearch(
            database=databases[0],
            email=args.email,
            api_key=args.api_key,
            tool=args.tool
        )
        databases_list = ncbi.list_databases()
        output = "Available NCBI Databases:\n"
        output += '\n'.join(f"  - {db}" for db in databases_list)
        write_output(output, args.output)
        return

    # Show database info if requested
    if args.db_info:
        for database in databases:
            ncbi = NCBISearch(
                database=database,
                email=args.email,
                api_key=args.api_key,
                tool=args.tool
            )
            info = ncbi.info()
            if 'error' in info:
                print(f"Error for {database}: {info['error']}", file=sys.stderr)
            else:
                if len(databases) > 1:
                    print(f"\n=== Database: {database} ===", file=sys.stderr)
                write_output(json.dumps(info, indent=2), args.output)
        return

    # Build query from terms file or use provided query
    query = args.query
    if args.terms_file:
        try:
            with open(args.terms_file, 'r', encoding='utf-8') as f:
                terms = [line.strip() for line in f if line.strip() and not line.strip().startswith('#')]

            if not terms:
                parser.error(f"No valid terms found in {args.terms_file}")

            # Build OR query
            query = ' OR '.join(f'({term})' for term in terms)

        except FileNotFoundError:
            parser.error(f"Terms file not found: {args.terms_file}")
        except Exception as e:
            parser.error(f"Error reading terms file: {e}")

    # Require query for search/count operations
    if not query and not args.list_databases and not args.db_info and not args.db_stats:
        parser.error("Either query (-q/--query) or terms file (-t/--terms-file) is required")

    # Perform count only if requested
    if args.count:
        total_count = 0
        for database in databases:
            ncbi = NCBISearch(
                database=database,
                email=args.email,
                api_key=args.api_key,
                tool=args.tool
            )
            count = ncbi.count(query)
            if len(databases) > 1:
                print(f"# {database}: {count}", file=sys.stderr)
            total_count += count
        
        if len(databases) > 1:
            write_output(f"Total: {total_count}", args.output)
        else:
            write_output(f"{total_count}", args.output)
        if db:
            db.close()
        return

    # Search for UIDs across all specified databases
    all_results = {}  # Store results by database
    all_uids_combined = []  # Combined list for non-summary output
    
    for database in databases:
        print(f"# Searching {database} for: {query[:100]}...", file=sys.stderr)
        
        # Create NCBI search instance for this database
        ncbi = NCBISearch(
            database=database,
            retmax=args.limit if args.limit > 0 else 10000,
            email=args.email,
            api_key=args.api_key,
            tool=args.tool
        )
        
        search_kwargs = {}
        if args.sort:
            search_kwargs['sort'] = args.sort
        if args.datetype:
            search_kwargs['datetype'] = args.datetype
        if args.mindate:
            search_kwargs['mindate'] = args.mindate
        if args.maxdate:
            search_kwargs['maxdate'] = args.maxdate

        if args.limit == 0:
            # Get all results with pagination
            uids = ncbi.search_all(query, max_results=0, **search_kwargs)
        else:
            # Get limited results
            result = ncbi.search(query, **search_kwargs)
            if 'error' in result:
                print(f"Error for {database}: {result['error']}", file=sys.stderr)
                continue
            uids = result.get('esearchresult', {}).get('idlist', [])

        print(f"# Retrieved {len(uids)} UIDs from {database}", file=sys.stderr)
        
        # Store results for this database
        all_results[database] = {
            'uids': uids,
            'ncbi': ncbi
        }
        all_uids_combined.extend(uids)

    print(f"# Total UIDs retrieved: {len(all_uids_combined)}", file=sys.stderr)

    # Process results for each database
    for database in databases:
        if database not in all_results:
            continue
            
        uids = all_results[database]['uids']
        ncbi = all_results[database]['ncbi']
        
        # Filter for new results if requested
        new_uids = uids
        if args.new_only and db:
            seen = db.get_seen_uids(database)
            new_uids = [uid for uid in uids if uid not in seen]
            print(f"# Found {len(new_uids)} new records in {database} not in database", file=sys.stderr)

        # Add to database if requested
        if args.add_to_db and db and new_uids:
            db.add_uids(new_uids, database)
            print(f"# Added {len(new_uids)} UIDs from {database} to database", file=sys.stderr)
        
        # Update the results with filtered UIDs
        all_results[database]['filtered_uids'] = new_uids

    # Output results
    if args.fetch_summaries:
        # Fetch summaries for each database
        all_summaries_output = []
        
        for database in databases:
            if database not in all_results:
                continue
                
            new_uids = all_results[database]['filtered_uids']
            ncbi = all_results[database]['ncbi']
            
            if not new_uids:
                continue
            
            print(f"# Fetching summaries from {database}...", file=sys.stderr)
            all_summaries = {'result': {'uids': []}}
            batch_size = 500  # NCBI recommended batch size

            for i in range(0, len(new_uids), batch_size):
                batch = new_uids[i:i + batch_size]
                summaries = ncbi.summary(batch)
                
                if 'result' in summaries:
                    # Merge results
                    if not all_summaries['result'].get('uids'):
                        all_summaries['result']['uids'] = []
                    all_summaries['result']['uids'].extend(summaries['result'].get('uids', []))
                    
                    # Add individual records
                    for uid in batch:
                        if str(uid) in summaries['result']:
                            all_summaries['result'][str(uid)] = summaries['result'][str(uid)]
                
                print(f"# Fetched summaries for {min(i + batch_size, len(new_uids))}/{len(new_uids)} UIDs from {database}",
                      file=sys.stderr)

            # Format summaries based on requested format
            custom_fields = None
            if args.summary_fields:
                custom_fields = [f.strip() for f in args.summary_fields.split(',')]
            
            formatted_output = format_summaries(
                all_summaries, 
                format_type=args.summary_format,
                custom_fields=custom_fields,
                database=database
            )
            
            # Add database identifier for multi-database searches
            if len(databases) > 1 and args.summary_format != 'full':
                # Add database field to each line
                lines = formatted_output.split('\n')
                modified_lines = []
                for line in lines:
                    if line.strip():
                        record = json.loads(line)
                        record['database'] = database
                        modified_lines.append(json.dumps(record, ensure_ascii=False))
                formatted_output = '\n'.join(modified_lines)
            
            all_summaries_output.append(formatted_output)
        
        # Combine all outputs
        final_output = '\n'.join(all_summaries_output)
        write_output(final_output, args.output)

    elif args.fetch_records:
        # Fetch full records for each database
        all_records = []
        
        for database in databases:
            if database not in all_results:
                continue
                
            new_uids = all_results[database]['filtered_uids']
            ncbi = all_results[database]['ncbi']
            
            if not new_uids:
                continue
            
            print(f"# Fetching {args.fetch_records} records from {database}...", file=sys.stderr)
            records = ncbi.fetch(new_uids, rettype=args.fetch_records, retmode=args.retmode)
            
            if len(databases) > 1:
                all_records.append(f"# Database: {database}\n{records}")
            else:
                all_records.append(records)
        
        write_output('\n'.join(all_records), args.output)

    else:
        # Just output UIDs
        combined_uids = []
        for database in databases:
            if database not in all_results:
                continue
            uids = all_results[database]['filtered_uids']
            
            # Add database prefix for multiple databases in non-JSON formats
            if len(databases) > 1 and args.format != 'json':
                combined_uids.extend([f"{database}:{uid}" for uid in uids])
            else:
                combined_uids.extend(uids)
        
        output = format_output(combined_uids, args.format)
        write_output(output, args.output)

    # Close database connection
    if db:
        db.close()


if __name__ == '__main__':
    main()
