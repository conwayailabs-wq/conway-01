import urllib.request
import json

# Try to search GitHub for Conway automaton
try:
    req = urllib.request.Request('https://api.github.com/search/repositories?q=conway+autonomous+agent+automaton+in:name', 
                                  headers={'User-Agent': 'Mozilla/5.0'})
    response = urllib.request.urlopen(req, timeout=10)
    data = json.loads(response.read())
    print('Resultados da busca:', data.get('total_count', 0))
    items = data.get('items', [])
    for item in items[:3]:
        print(f'  {item["full_name"]}: {item["html_url"]}')
except Exception as e:
    print(f'Search error: {e}')
    print(f'Erro detalhes: {type(e).__name__}: {e}')