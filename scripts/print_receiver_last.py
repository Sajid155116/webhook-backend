import json
import urllib.request

print(urllib.request.urlopen("http://receiver:8089/last", timeout=5).read().decode())
