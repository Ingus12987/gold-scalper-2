# PEPE simulācija un XRP novērošana

Termux ar Python 3.10+ un curl. Pirmā palaišana no atsevišķas mapes:

```sh
python -m pip install 'websockets>=14,<17'
curl -fLsS https://raw.githubusercontent.com/Ingus12987/gold-scalper-2/pepe-demo/pepe_demo/radar.py -o radar.py
python radar.py
```

Atkārtoti: `python radar.py`. Apturēt: Ctrl+C. Process strādā, kamēr Termux ir aktīvs un ir internets. Tas nav serveris. `radar.py` neprasa atslēgas. Publiskā BingX plūsma: 1000PEPE-USDT un XRP-USDT. XRP šeit tikai novēro. Biržas darījumu skaits nav bota pozīciju skaits.

PEPE izmanto 35 slēgtās 1m sveces. Ja dati kavējas, ieeju izlaiž. Pirmoreiz iegūst līdz 1440 sveču un mācās no pabeigtiem simulētiem piemēriem. Izeju pārbauda pēc pienākušajiem darījumiem. Plūsmas pārrāvumos cenas var iztrūkt. Atvērtai simulācijai pēc pārtraukuma pieskaita vismaz stopa zaudējumu, to nemācās. Atmiņa: ~/pepe_paper_v2.json, notikumi: ~/pepe_paper_v2.jsonl.

Viena pozīcija, 20 USDT × 10, SL 0,3 %, TP 0,6 %, sekojošā izeja pēc +0,35 % un atkāpšanās par 0,15 procentpunktiem. Viena saglabāta sesija līdz 20 slēgtiem darījumiem vai 10 USDT slēgto darījumu kritumam no maksimuma. Tad turpina tikai novērošanu un mācību piemērus. Pārstartēšana neatceļ limitus. Pēc vismaz 8 piemēriem vienā virzienā prognozi aprēķina no neto rezultātiem, lielāku svaru dodot neseniem un līdzīgiem signāliem. Negatīvu prognozi izlaiž, iznākumu turpina novērot atsevišķi.

## Pārbaude 2026-12-25

Vēsturisks izmēģinājums ar 10 073 BingX 1000PEPE-USDT minūtēm no 2026-12-18 20:35 līdz 2026-12-25 20:27 UTC ieskaitot. Ieeja nākamajā open, vispirms SL, tad TP. Pieņēmumi katrā virzienā: 0,05 % komisija un 0,03 % izpildes novirze ar spreda daļu, finansējums 0,01 % uz astoņām stundām proporcionāli laikam. Stress divkāršo izmaksas. Šeit sāk bez iesildīšanas pirms pirmās sveces.

| Variants | Slēgti | Uzvaras | Neto USDT |
|---|---:|---:|---:|
| Fiksēta bāze | 20 | 9 | −1,012 |
| Ar pielāgošanos | 7 | 4 | −1,147 |
| Bāze, stress | 20 | 9 | −6,223 |
| Ar pielāgošanos, stress | 0 | 0 | 0 |

Bāze ir salīdzinājums ar fiksētām izejām bez filtra, nevis vecā VST bota darījumu vēsture. Sesijas var beigties dažādos laikos. Simulācija nav pierādījusi priekšrocību. Pārbaude ar failu: `python radar.py --replay candles.json` (BingX klines data masīvs, tikai slēgtās 1m sveces). Testi: `python -m unittest discover -s pepe_demo` no repozitorija saknes.

Atsevišķais `bot.py` sazinās tikai ar VST. Tam joprojām vajadzīgs check_connection.py un privāta pieslēgšanās. Versija 2 mācībām pieņem tikai unikāli piesaistītu aizvērtas pozīcijas netProfit momentuzņēmumu (vēlāk var mainīties). Vecie konta izmaiņu ieraksti paliek žurnālā, bet netiek izmantoti kā konkrētu pozīciju peļņa. Neskaidras atbildes aptur sesiju. Šo daļu pārbaudījām ar imitētām atbildēm. Radara prognozes netiek automātiski sūtītas uz VST.
