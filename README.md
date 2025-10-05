# NCBI Multi-Database Search - Quick Reference

## Basic Command Structure

```bash
python ncbi_search.py -d DATABASE1,DATABASE2 -q "QUERY" [OPTIONS]
```

## Real-World Examples

### Example 1: Ancient DNA Research
Search for ancient DNA projects and sequences:

```bash
python ncbi_search.py \
  -d bioproject,sra,biosample \
  -q "ancient DNA" \
  -l 50 \
  --fetch-summaries \
  --summary-format compact \
  -e your@email.com \
  -O ancient_dna_results.jsonl
```

### Example 2: Microbiome Studies
Find microbiome data across multiple databases:

```bash
python ncbi_search.py \
  -d bioproject,biosample,sra \
  -q "human gut microbiome" \
  --fetch-summaries \
  --summary-format custom \
  --summary-fields "project_acc,organism_name,title,registration_date" \
  -e your@email.com \
  -l 100
```

### Example 3: Track New Submissions
Monitor for new submissions across databases:

```bash
# First run - saves results
python ncbi_search.py \
  -d bioproject,sra \
  -q "metagenome" \
  --mindate 2024/01/01 \
  --add-to-db \
  -e your@email.com

# Later runs - only show new results
python ncbi_search.py \
  -d bioproject,sra \
  -q "metagenome" \
  --mindate 2024/01/01 \
  --new-only \
  --add-to-db \
  --fetch-summaries \
  --summary-format compact \
  -e your@email.com
```

### Example 4: Search from Terms File
Use your original command with the fix:

```bash
python ncbi_search.py \
  -t search_terms.txt \
  -d bioproject,sra \
  -l 100 \
  --fetch-summaries \
  --summary-format custom \
  --summary-fields "project_acc,registration_date,project_title,organism_name" \
  -e your@email.com \
  -O results.jsonl
```

### Example 5: Count Results Only
Quick count across databases:

```bash
python ncbi_search.py \
  -d bioproject,sra,biosample \
  -q "CRISPR" \
  --count \
  -e your@email.com
```

Output:
```
# bioproject: 1234
# sra: 5678
# biosample: 3456
Total: 10368
```

### Example 6: Get Database Info
Check available fields for multiple databases:

```bash
python ncbi_search.py \
  -d bioproject,sra \
  --db-info \
  -e your@email.com
```

## Common Database Combinations

### Genomics Projects
```bash
-d bioproject,biosample,sra,assembly
```

### Literature + Data
```bash
-d pubmed,pmc,bioproject
```

### Sequence Data
```bash
-d nuccore,protein,gene
```

### Variation Studies
```bash
-d clinvar,snp,dbvar
```

## Output Processing

### Parse JSONL Output (compact/custom format)
```bash
# Extract just project accessions
grep -o '"project_acc":"[^"]*"' results.jsonl | cut -d'"' -f4

# Filter by database
grep '"database":"bioproject"' results.jsonl

# Count results per database
grep -o '"database":"[^"]*"' results.jsonl | sort | uniq -c

# Use jq for better processing
cat results.jsonl | jq -r 'select(.database == "bioproject") | .project_acc'
```

### Combine with Other Tools
```bash
# Search, extract UIDs, download with another tool
python ncbi_search.py -d sra -q "ancient metagenome" -l 1000 -e your@email.com | \
  while read uid; do
    # Process each UID
    echo "Processing $uid"
  done
```

## Best Practices

1. **Always use email**: `-e your@email.com`
2. **Use API key for large jobs**: `-k YOUR_API_KEY`
3. **Start with small limits**: `-l 10` to test, then increase
4. **Save results**: Use `-O filename.jsonl` for important searches
5. **Track searches**: Use `--add-to-db` and `--new-only` for monitoring
6. **Check counts first**: Use `--count` before downloading large datasets

## Troubleshooting

### 403 Forbidden Errors
- Add email: `-e your@email.com`
- Get API key from NCBI and use: `-k YOUR_API_KEY`
- Check if you're hitting rate limits

### No Results
- Test each database separately
- Use `--count` to see if results exist
- Try broader search terms
- Check database spelling

### Too Many Results
- Add date filters: `--mindate 2024/01/01 --maxdate 2024/12/31`
- Use more specific search terms
- Use field tags: `ancient DNA[Title]`
- Limit results: `-l 100`

## Field Names by Database

### BioProject Common Fields
- project_acc
- project_title
- project_description
- organism_name
- registration_date
- submitter_organization

### SRA Common Fields
- run
- experiment
- sample
- study
- expxml
- runs

### BioSample Common Fields
- accession
- title
- organism
- sampledata
- taxonomy_name

### PubMed Common Fields
- pmid
- pubdate
- title
- authors
- source
- fulljournalname

Use `--db-info` to see all available fields for a database.
