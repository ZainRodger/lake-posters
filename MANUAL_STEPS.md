# Manual steps (the APIs can't do these)

1. **Import the Etsy listings into Printful** so orders route automatically. As of 13:50 UTC on Dec 19
   Printful had imported none of the 50 live listings. Open Printful > Stores > LakeLineStudio and refresh
   or import the Etsy products. Then run `python -m lake_posters.publish link-all`, which links every
   size, paper and style to its print file (already in Printful's file library).
   The print-file repo (ZainRodger/lake-poster-printfiles) is no longer needed: delete it or make it private.
2. **Opt out of Offsite Ads**: Etsy Shop Manager > Settings > Advertising. Prices assume this; a sale
   through an offsite ad would cut margin to 16-23% (see data/prices.csv).
3. **Shop policies and FAQ**: Etsy refused this text through the API ("not eligible for EU Terms").
   Paste it into Shop Manager > Settings > Policies (and the FAQ part into the shop FAQ):

```
Damaged or misprinted prints are reprinted free. Send a photo within 30 days of delivery and I'll send a new print at no cost.

Shipping: free to US addresses. Prints are made to order, ship in 2-5 business days and usually arrive 4-6 business days after shipping, rolled in a tube. I ship to the US only.

Returns: because each print is made to order, I don't accept returns or exchanges for change of mind.

FAQ
Is the print framed? No. Prints are unframed; the room photos show them in a frame for scale.
What sizes and papers are there? 12x16 or 18x24 inches, on Enhanced Matte or Premium Luster paper.
Who prints it? I design every map. My production partner, Printful, prints and ships it from the US.
Can you make my lake? Yes. Message me with the lake name and state.
Can you add a name, date or marked spot? Message me before ordering and I'll tell you what's possible.

Map data (c) OpenStreetMap contributors, available under the Open Database License (openstreetmap.org/copyright).
```

4. **About section**: no API for it. Suggested text, in one voice:

```
I'm the designer behind Lake Line Studio. I make lake map posters from OpenStreetMap data: the true
shoreline, the roads around it and the towns people know. Each print is made to order by my production
partner, Printful, and ships free in the US. Don't see your lake? Message me.
```

5. **Printful packing slip** (OpenStreetMap credit on every order): this API token can't change store
   settings. Printful > Stores > LakeLineStudio > Settings > Packing slip > Custom message:

```
Map data (c) OpenStreetMap contributors, available under the Open Database License. openstreetmap.org/copyright
```
