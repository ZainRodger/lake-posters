# Top 50 lakes to list first

Ranked by **km of residential lane within 150 m of the shore**, a proxy for lakeside homes measured from OpenStreetMap road data (Census TIGER, consistent across states). **Etsy listing counts are not measured**: Etsy blocks automated searches. Fill `data/etsy_counts.csv` from your own searches and rerun `python scripts/rank_lakes.py` to fold competition in.

OSM building counts are shown for context only: coverage is uneven (sparse in rural Michigan). *Waterfront share* = buildings within 100 m ÷ within 300 m; low values (e.g. Lake Monona) mean a city shore rather than cottages.

| # | Lake | State | Shore lanes (km) | OSM buildings ≤100 m | Waterfront share | Area (km²) |
|---|---|---|---:|---:|---:|---:|
| 1 | Lake Winnipesaukee | NH | 207.9 | 2403 | 0.69 | 180.1 |
| 2 | Lake Minnetonka | MN | 111.8 | 844 | 0.45 | 54.6 |
| 3 | Lake Winnebago | WI | 105.2 | 4824 | 0.56 | 534.5 |
| 4 | Lake George | NY | 88.2 | 995 | 0.54 | 115.3 |
| 5 | Oneida Lake | NY | 81.0 | 2322 | 0.6 | 207.4 |
| 6 | Lake Vermilion | MN | 79.1 | 475 | 0.87 | 157.4 |
| 7 | Cayuga Lake | NY | 77.5 | 2888 | 0.7 | 173.9 |
| 8 | Seneca Lake | NY | 77.3 | 2137 | 0.61 | 175.6 |
| 9 | Leech Lake | MN | 74.1 | 272 | 0.52 | 417.4 |
| 10 | Keuka Lake | NY | 73.4 | 2959 | 0.78 | 46.6 |
| 11 | Chautauqua Lake | NY | 69.3 | 3087 | 0.48 | 53.4 |
| 12 | Mille Lacs Lake | MN | 66.8 | 57 | 0.32 | 518.3 |
| 13 | Great Sacandaga Lake | NY | 61.9 | 2152 | 0.44 | 101.0 |
| 14 | Houghton Lake | MI | 59.1 | 67 | 0.45 | 81.6 |
| 15 | Lake Charlevoix | MI | 44.4 | 82 | 0.46 | 69.6 |
| 16 | Canandaigua Lake | NY | 42.3 | 1796 | 0.66 | 42.4 |
| 17 | Lake Wissota | WI | 40.5 | 4 | 0.09 | 22.0 |
| 18 | Castle Rock Lake | WI | 40.1 | 99 | 0.6 | 57.7 |
| 19 | Higgins Lake | MI | 38.9 | 73 | 0.69 | 41.4 |
| 20 | Lake Sunapee | NH | 38.1 | 911 | 0.72 | 16.8 |
| 21 | Lake Winnisquam | NH | 37.6 | 77 | 0.28 | 17.4 |
| 22 | Gull Lake | MN | 37.5 | 61 | 0.75 | 40.1 |
| 23 | Green Lake | WI | 35.5 | 771 | 0.54 | 32.7 |
| 24 | Cass Lake | MI | 32.2 | 884 | 0.54 | 5.3 |
| 25 | Walloon Lake | MI | 32.0 | 60 | 0.54 | 18.6 |
| 26 | Mullett Lake | MI | 31.8 | 892 | 0.69 | 68.0 |
| 27 | Skaneateles Lake | NY | 31.5 | 1391 | 0.62 | 35.4 |
| 28 | Torch Lake | MI | 31.1 | 37 | 0.31 | 76.1 |
| 29 | Burt Lake | MI | 28.6 | 262 | 0.76 | 70.5 |
| 30 | Spring Lake | MI | 28.0 | 589 | 0.46 | 4.4 |
| 31 | Greenwood Lake | NY | 26.7 | 25 | 0.53 | 7.6 |
| 32 | Squam Lake | NH | 26.6 | 19 | 0.42 | 27.6 |
| 33 | Lake Mendota | WI | 26.5 | 1225 | 0.36 | 40.1 |
| 34 | Gun Lake | MI | 26.2 | 59 | 0.46 | 11.1 |
| 35 | Lake Monona | WI | 26.1 | 1540 | 0.3 | 13.7 |
| 36 | Owasco Lake | NY | 25.4 | 848 | 0.65 | 27.4 |
| 37 | Lake Leelanau | MI | 25.1 | 40 | 0.23 | 35.1 |
| 38 | Lake Orion | MI | 23.2 | 97 | 0.34 | 2.0 |
| 39 | Hubbard Lake | MI | 22.9 | 33 | 0.87 | 35.6 |
| 40 | Lake Koshkonong | WI | 22.8 | 78 | 0.19 | 43.2 |
| 41 | Lake Osakis | MN | 22.8 | 128 | 0.41 | 25.7 |
| 42 | Hamlin Lake | MI | 22.0 | 2 | 0.22 | 18.8 |
| 43 | Great East Lake | NH | 22.0 | 2 | 1.0 | 7.1 |
| 44 | Lake Okauchee | WI | 21.9 | 49 | 0.86 | 5.0 |
| 45 | Lake Minnewaska | MN | 21.8 | 117 | 0.37 | 32.4 |
| 46 | Otter Tail Lake | MN | 21.7 | 17 | 0.61 | 56.8 |
| 47 | Delavan Lake | WI | 21.6 | 18 | 0.4 | 7.7 |
| 48 | Schroon Lake | NY | 21.6 | 567 | 0.52 | 17.0 |
| 49 | Petenwell Lake | WI | 21.4 | 48 | 0.66 | 98.3 |
| 50 | Detroit Lake | MN | 21.2 | 744 | 0.54 | 12.9 |
