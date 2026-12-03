"""
Break-screen messages for Steady Pomodoro.

`{name}` is swapped for the name set in Settings → Breaks (or "friend" if it's empty).
"""

from __future__ import annotations

import random

KINDS = [
    ("inspiration", "Inspirational quotes"),
    ("islamic", "Qur'an and hadith"),
    ("roast", "Roasts (you've been warned)"),
    ("facts", "History & niche facts"),
]

# The "Message style" drop-down in Settings -> Breaks.
MODES = [
    ("mix", "A mix of the kinds I tick below"),
    ("inspiration", "Inspirational quotes only"),
    ("islamic", "Qur'an and hadith only"),
    ("roast", "Roasts only"),
    ("facts", "History & niche facts only"),
    ("custom", "Only my own messages"),
    ("off", "No messages (just \u201cLook away, stand up\u201d)"),
]

INSPIRATION = [
    ("We are what we repeatedly do. Excellence, then, is not an act, but a habit.", "Will Durant"),
    ("I fear not the man who has practised 10,000 kicks once, but I fear the man who has "
     "practised one kick 10,000 times.", "Bruce Lee"),
    ("Success is the sum of small efforts, repeated day in and day out.", "Robert Collier"),
    ("It does not matter how slowly you go as long as you do not stop.", "Attributed to Confucius"),
    ("The roots of education are bitter, but the fruit is sweet.", "Attributed to Aristotle"),
    ("An investment in knowledge pays the best interest.", "Attributed to Benjamin Franklin"),
    ("Energy and persistence conquer all things.", "Benjamin Franklin"),
    ("Drop by drop is the water pot filled.", "Attributed to the Buddha"),
    ("You don't have to be great to start, but you have to start to be great.", "Zig Ziglar"),
    ("Almost everything will work again if you unplug it for a few minutes, including you.",
     "Anne Lamott"),
    ("Rest is not idleness.", "John Lubbock"),
    ("Amateurs sit and wait for inspiration, the rest of us just get up and go to work.",
     "Stephen King"),
    ("Genius is one percent inspiration and ninety-nine percent perspiration.", "Thomas Edison"),
    ("Hard work beats talent when talent doesn't work hard.", "Tim Notke"),
    ("Don't watch the clock; do what it does. Keep going.", "Sam Levenson"),
    ("Learning never exhausts the mind.", "Attributed to Leonardo da Vinci"),
]

ISLAMIC = [
    ("Indeed, with hardship comes ease.", "Qur'an 94:6", "إِنَّ مَعَ الْعُسْرِ يُسْرًا"),
    ("Allah does not burden a soul beyond what it can bear.", "Qur'an 2:286", "لَا يُكَلِّفُ اللَّهُ نَفْسًا إِلَّا وُسْعَهَا"),
    ("And say: My Lord, increase me in knowledge.", "Qur'an 20:114", "وَقُلْ رَبِّ زِدْنِي عِلْمًا"),
    ("Surely in the remembrance of Allah do hearts find rest.", "Qur'an 13:28", "أَلَا بِذِكْرِ اللَّهِ تَطْمَئِنُّ الْقُلُوبُ"),
    ("So remember Me, and I will remember you.", "Qur'an 2:152", "فَاذْكُرُونِي أَذْكُرْكُمْ"),
    ("Seek help through patience and prayer.", "Qur'an 2:45", "وَاسْتَعِينُوا بِالصَّبْرِ وَالصَّلَاةِ"),
    ("Do not lose heart and do not grieve.", "Qur'an 3:139", "وَلَا تَهِنُوا وَلَا تَحْزَنُوا"),
    ("Are those who know equal to those who do not know?", "Qur'an 39:9", "هَلْ يَسْتَوِي الَّذِينَ يَعْلَمُونَ وَالَّذِينَ لَا يَعْلَمُونَ"),
    ("And whoever relies upon Allah, He is sufficient for them.", "Qur'an 65:3", "وَمَنْ يَتَوَكَّلْ عَلَى اللَّهِ فَهُوَ حَسْبُهُ"),
    ("Read, in the name of your Lord who created.", "Qur'an 96:1", "اقْرَأْ بِاسْمِ رَبِّكَ الَّذِي خَلَقَ"),
    ("A person will have nothing except what they strive for.", "Qur'an 53:39", "وَأَنْ لَيْسَ لِلْإِنْسَانِ إِلَّا مَا سَعَى"),
    ("Whoever takes a path seeking knowledge, Allah makes easy for them a path to Paradise.",
     "The Prophet ﷺ, Sahih Muslim"),
    ("The deeds most beloved to Allah are the most consistent, even if they are small.",
     "The Prophet ﷺ, Bukhari & Muslim"),
    ("There are two blessings many people lose out on: health and free time.",
     "The Prophet ﷺ, Sahih al-Bukhari"),
    ("Strive for what benefits you, seek Allah's help, and do not give up.",
     "The Prophet ﷺ, Sahih Muslim"),
    ("Actions are only by intentions.", "The Prophet ﷺ, Bukhari & Muslim"),
    ("Make things easy and do not make them hard.", "The Prophet ﷺ, Sahih al-Bukhari"),
    ("Tie your camel, then put your trust in Allah.", "The Prophet ﷺ, Jami' at-Tirmidhi"),
    ("How wonderful is the affair of the believer: all of it is good for them.",
     "The Prophet ﷺ, Sahih Muslim"),
    ("Take advantage of five before five: your youth before old age, your health before "
     "sickness, your wealth before poverty, your free time before you are busy, and your "
     "life before death.", "The Prophet ﷺ, al-Hakim"),
    ("Knowledge is not what is memorised. Knowledge is what benefits.", "Imam al-Shafi'i"),
]

ROASTS = [
    "{name}, you hit “Again” on that card so many times it started calling you by your first name.",
    "{name}, your retention is so low Anki opened a missing persons case on your last ten cards.",
    "Take the break, {name}. Even your neurons just filed for workers' comp.",
    "Five minutes, {name}. Don't touch your phone. We both know “just checking one thing” is how you lost 2019.",
    "{name}, if procrastination was on the syllabus you'd have tenure by now.",
    "Stand up, {name}. That chair has carried you harder than any group project partner ever did.",
    "Drink some water, {name}. Your brain is 75% water and right now it's running on vibes.",
    "{name}, you said “one more card” like a gambler says “one more hand.”",
    "The algorithm isn't broken, {name}. It has just seen you study.",
    "{name}, this is a break. Not a sabbatical. Don't get comfortable.",
    "{name}, you pressed “Good” on that last card like you were lying to a cop.",
    "Spaced repetition was designed by scientists, {name}. Your study schedule was designed by a raccoon.",
    "Stretch, {name}. You've been hunched over so long your spine wants to speak to your manager.",
    "Go outside, {name}. Remind the sun what you look like.",
    "{name}, those cards aren't hard. You're just meeting them for the first time. Every. Single. Time.",
    "{name}, your memory is like a group chat on mute. Stuff goes in, nobody reads it.",
    "Rest up, {name}. Tomorrow's reviews are coming, and they know where you live.",
    "{name}, you study like you're being paid in exposure.",
    "Relax, {name}. Einstein failed too. Not like this. But he failed.",
    "{name}, if your deck had reviews online they'd say “nice place, owner never shows up.”",
    "{name}, you've got more overdue cards than excuses, and you've got a lot of excuses.",
    "Look at you, {name}, finishing a whole focus session. Somebody call your mum.",
    "{name}, you blinked at that card like it owed you money. It didn't. You owed it an answer.",
    "Break time, {name}. Walk around. Your legs think you left them.",
    "{name}, your brain just asked for a break and honestly? It earned it more than you did.",
]

# (fact, "Discipline · when")
FACTS = [
    # --- science and medicine
    ("Alexander Fleming noticed penicillin in 1928 after coming back from holiday to find mould "
     "killing the bacteria on a petri dish he'd left out.", "Science · 1928"),
    ("In 1847 Ignaz Semmelweis cut deaths on his Vienna maternity ward by making doctors wash "
     "their hands in chlorinated lime. Many colleagues rejected the idea.", "Medicine · 1847"),
    ("Marie Curie's notebooks are still radioactive. They're kept in lead-lined boxes, and readers "
     "sign a waiver to see them.", "Science · 1890s–1930s"),
    ("Carl Scheele found oxygen around 1771–72, before Joseph Priestley did in 1774, but "
     "Priestley published first and usually gets the credit.", "Chemistry · 1770s"),
    ("In 1947 Grace Hopper's team found a moth stuck in the Harvard Mark II computer and taped it "
     "into the logbook as the “first actual case of bug being found.”", "Computing · 1947"),
    ("Around 1011 Ibn al-Haytham argued in his Book of Optics that we see because light enters the "
     "eye, not because the eye sends out rays, and he tested ideas by experiment.", "Science · 11th century"),
    ("The word “algorithm” comes from the name of al-Khwarizmi, and “algebra” "
     "comes from al-jabr in the title of his book.", "Mathematics · 9th century"),
    ("Around 240 BC Eratosthenes estimated the Earth's circumference by comparing shadows in Syene "
     "and Alexandria, and got remarkably close.", "Geography · c. 240 BC"),
    ("Henrietta Lacks' cells, taken in 1951 without her consent, became HeLa, the first human "
     "cells to keep reproducing in a lab. They're still used in research today.", "Medicine · 1951"),
    ("Hollywood actress Hedy Lamarr co-patented a frequency-hopping system in 1942 with composer "
     "George Antheil. The same idea later fed into wireless tech.", "Engineering · 1942"),
    ("The first X-ray photo of a human body part, taken by Wilhelm Röntgen in 1895, shows "
     "his wife Anna Bertha's hand and her wedding ring.", "Physics · 1895"),
    ("A day on Venus (one full spin, about 243 Earth days) is longer than its year (about "
     "225 Earth days).", "Astronomy"),
    ("Neptune was found by maths first. Urbain Le Verrier predicted where it should be, and in "
     "1846 Johann Galle spotted it within about a degree of that spot.", "Astronomy · 1846"),
    ("Pluto was discovered in 1930 by 24-year-old Clyde Tombaugh. Its name was suggested by "
     "Venetia Burney, an 11-year-old girl in Oxford.", "Astronomy · 1930"),
    ("Some of Clyde Tombaugh's ashes flew aboard New Horizons, which passed Pluto in 2015.",
     "Space · 2015"),
    ("Mendeleev left gaps in his 1869 periodic table for elements nobody had found yet. Gallium, "
     "scandium and germanium turned up to fill them within 17 years.", "Chemistry · 1869"),
    ("During the 1854 cholera outbreak in London, John Snow traced cases to one water pump on "
     "Broad Street and had its handle removed.", "Medicine · 1854"),
    ("“Vaccine” comes from vacca, Latin for cow. Edward Jenner's 1796 smallpox "
     "vaccine used material from cowpox.", "Medicine · 1796"),
    ("Smallpox is the only human disease ever wiped out. The last natural case was Ali Maow "
     "Maalin in Somalia in 1977, and the WHO declared it eradicated in 1980.", "Medicine · 1980"),
    ("The Antikythera mechanism, pulled from a Greek shipwreck in 1901, is a geared device over "
     "2,000 years old that predicted eclipses. It's often called the first analogue computer.",
     "Technology · c. 100 BC"),
    ("In 1229 a monk scraped Archimedes' writings off parchment and reused it for a prayer book. "
     "Scientists recovered the hidden text with imaging in the 2000s.", "History of science"),
    ("Tardigrades, tiny “water bears”, survived being exposed to open space on a "
     "satellite mission in 2007.", "Biology · 2007"),
    ("Bananas are very slightly radioactive because they contain potassium-40.", "Physics"),
    ("Octopuses have three hearts and blue, copper-based blood.", "Biology"),
    ("Sharks are older than trees. Sharks go back roughly 450 million years, while the first "
     "trees came along about 385 million years ago.", "Biology"),
    ("Wombats produce cube-shaped poo, a trick of how their intestines stretch.", "Biology"),
    ("Helium was found in the Sun before it was found on Earth: first as a mystery line in "
     "sunlight in 1868, then isolated on Earth in 1895.", "Chemistry · 1868"),
    ("Einstein's 1921 Nobel Prize was for explaining the photoelectric effect, not for relativity.",
     "Physics · 1921"),
    ("Brahmagupta set out rules for calculating with zero as a number in 628 AD.",
     "Mathematics · 628"),
    ("Ramanujan, largely self-taught, mailed G. H. Hardy pages of theorems in 1913. Hardy later "
     "called 1729 dull, and Ramanujan pointed out it's the smallest number you can write as the "
     "sum of two cubes in two ways.", "Mathematics · 1913"),
    ("Apollo 11's guidance computer had about 4 KB of working memory, far less than a modern "
     "calculator.", "Space · 1969"),
    ("Yuri Gagarin's first human orbit of Earth in 1961 lasted about 108 minutes.", "Space · 1961"),
    ("Roman seawalls got stronger over time. Seawater reacting with volcanic ash grows new "
     "crystals inside the concrete.", "Engineering · Roman era"),
    ("Around 1206, al-Jazari described dozens of machines, including his “elephant "
     "clock”, in the Book of Knowledge of Ingenious Mechanical Devices.", "Engineering · 1206"),

    # --- war and military
    ("The Anglo-Zanzibar War of 27 August 1896 lasted under an hour, about 38 to 45 minutes. "
     "It's the shortest war on record.", "War · 1896"),
    ("Hiroo Onoda kept fighting in the Philippine jungle until 1974, because no one with authority "
     "had told him WWII was over. His old commander flew out to relieve him.", "War · 1974"),
    ("In 1932 Australian soldiers with machine guns were sent to cull emus in Western Australia. "
     "The “Great Emu War” went badly for the soldiers.", "War · 1932"),
    ("The US “Ghost Army” of WWII fooled German forces with inflatable tanks, fake "
     "radio traffic and sound effects.", "War · 1944–45"),
    ("Polish mathematicians Marian Rejewski, Jerzy Różycki and Henryk Zygalski broke "
     "the German Enigma machine from 1932, years before Bletchley Park.", "War · 1932"),
    ("The Navajo code talkers' code used in the WWII Pacific was never broken.", "War · 1940s"),
    ("A carrier pigeon named Cher Ami delivered a message in 1918 that helped save the "
     "“Lost Battalion”, even though she'd been shot on the way.", "War · 1918"),
    ("During the Third Crusade, chroniclers say Saladin sent fruit and snow-chilled drinks to his "
     "enemy Richard the Lionheart when Richard fell ill.", "War · 1190s"),
    ("At Ain Jalut in 1260, the Mamluks under Qutuz and Baybars beat the Mongols and stopped "
     "their push into Egypt.", "War · 1260"),
    ("The Hundred Years' War between England and France actually lasted 116 years, from 1337 "
     "to 1453.", "War · 1337–1453"),
    ("In December 1914, soldiers on the Western Front called an unofficial Christmas truce. They "
     "sang carols, swapped gifts and in places played football in no man's land.", "War · 1914"),
    ("In 1453 Mehmed II had warships dragged overland on greased logs into Constantinople's "
     "Golden Horn, going around the great chain across its mouth.", "War · 1453"),
    ("In Operation Mincemeat (1943), British intelligence planted fake invasion plans on a corpse "
     "dressed as an officer and let it wash up in Spain. Germany fell for it.", "War · 1943"),
    ("Hannibal crossed the Alps in 218 BC with an army and about 37 war elephants.", "War · 218 BC"),
    ("The Siege of Leningrad lasted 872 days, from 1941 to 1944.", "War · 1941–44"),
    ("The US bought Alaska from Russia in 1867 for $7.2 million, about two cents an acre.",
     "History · 1867"),

    # --- geography
    ("France covers 12 time zones, more than any other country, thanks to its overseas territories.",
     "Geography"),
    ("Russia spans 11 time zones.", "Geography"),
    ("Canada holds roughly 60% of the world's lakes.", "Geography"),
    ("Point Nemo in the South Pacific is the farthest point from land. Often the closest humans "
     "are the astronauts on the International Space Station passing overhead.", "Geography"),
    ("The Dead Sea shore is the lowest land on Earth, over 430 metres below sea level.", "Geography"),
    ("The summit of Chimborazo in Ecuador is farther from Earth's centre than Everest's, because "
     "the planet bulges at the equator.", "Geography"),
    ("Africa is bigger than the US, China and India put together. Mercator maps make it look much "
     "smaller than it is.", "Geography"),
    ("Lake Baikal in Siberia is the world's deepest lake, at about 1,640 m, and holds around a fifth "
     "of the planet's unfrozen surface fresh water.", "Geography"),
    ("The Richat Structure in Mauritania, the “Eye of the Sahara”, is a ring of rock "
     "about 40 km across. Astronauts use it as a landmark.", "Geography"),
    ("Bir Tawil, between Egypt and Sudan, is a patch of land that neither country claims.",
     "Geography"),
    ("The Sahara was green grassland with lakes and hippos roughly 11,000 to 5,000 years ago.",
     "Geography"),
    ("Australia is wider than the Moon: about 4,000 km across, against the Moon's 3,474 km.",
     "Geography"),
    ("Istanbul sits on two continents, split between Europe and Asia by the Bosphorus.", "Geography"),
    ("Vatican City is about 0.44 km², smaller than New York's Central Park.", "Geography"),

    # --- history, culture and everything else
    ("Cleopatra lived closer in time to the Moon landing than to the building of the Great "
     "Pyramid of Giza.", "History"),
    ("Teaching at Oxford was going on by 1096, over two centuries before the Aztecs founded "
     "Tenochtitlan in 1325.", "History"),
    ("The University of al-Qarawiyyin in Fez, founded by Fatima al-Fihri in 859, is often called "
     "the oldest university still operating.", "Education · 859"),
    ("In the 800s scholars in Abbasid Baghdad translated Greek, Persian and Indian works into "
     "Arabic, preserving many texts Europe later relearned from.", "History · 9th century"),
    ("Mansa Musa of Mali gave away so much gold passing through Cairo on his way to Hajj in 1324 "
     "that gold prices there dropped for years.", "History · 1324"),
    ("Ibn Battuta travelled about 117,000 km over roughly 30 years in the 1300s, much farther "
     "than Marco Polo.", "Travel · 14th century"),
    ("Admiral Zheng He's Chinese treasure fleets sailed as far as East Africa between 1405 and 1433.",
     "Exploration · 1405–1433"),
    ("Norse sailors reached North America around 1000 AD. Tree rings from L'Anse aux Meadows in "
     "Newfoundland show wood was cut there in 1021.", "Exploration · 1021"),
    ("Sequoyah created a writing system for Cherokee in 1821 without having learned to read any "
     "language first.", "Language · 1821"),
    ("Hangul, the Korean alphabet, was created under King Sejong in 1443 so ordinary people "
     "could learn to read.", "Language · 1443"),
    ("Korea's Jikji, printed in 1377, is the oldest surviving book printed with movable metal "
     "type, from before Gutenberg.", "Printing · 1377"),
    ("“Admiral”, “alcohol”, “coffee” and “sugar” all "
     "came into English from Arabic.", "Language"),
    ("Enheduanna, a Mesopotamian priestess around 2300 BC, is the earliest author we know by name.",
     "Literature · c. 2300 BC"),
    ("The word “robot” first appeared in Karel Čapek's 1920 play R.U.R. His "
     "brother Josef suggested it.", "Literature · 1920"),
    ("Kongō Gumi, a Japanese temple builder founded in 578, ran as an independent company "
     "for over 1,400 years until 2006.", "Business · 578"),
    ("Nintendo started in 1889 making hanafuda playing cards.", "Business · 1889"),
    ("Fanta was invented in Germany in 1940, when wartime trade cut off Coca-Cola syrup.",
     "Business · 1940"),
    ("The Mona Lisa was stolen from the Louvre in 1911 and missing for two years. The theft made "
     "it far more famous.", "Art · 1911"),
    ("Beethoven was nearly deaf at the 1824 premiere of his Ninth Symphony. A singer had to turn "
     "him around to see the audience applauding.", "Music · 1824"),
    ("In the 1904 Olympic marathon, one runner rode part of the way in a car, and the winner, "
     "Thomas Hicks, was given strychnine and brandy mid-race.", "Sport · 1904"),
    ("Britain skipped 11 days in 1752 when it switched calendars: 2 September was followed by "
     "14 September.", "History · 1752"),
    ("Sweden had a 30 February in 1712, while it untangled a calendar mix-up.", "History · 1712"),
    ("Ethiopia's calendar has 13 months and runs about seven to eight years behind the Gregorian "
     "calendar.", "Culture"),
    ("Sufis in 15th-century Yemen were among the first to drink coffee, to stay awake for night "
     "prayers.", "Food · 15th century"),
    ("The tulips behind the Dutch “tulip mania” of 1637 first came to Europe from "
     "the Ottoman Empire.", "Economics · 1637"),
    ("The workers who built the Giza pyramids were paid labourers with their own villages, not "
     "slaves as often pictured.", "Archaeology"),
    ("Only a handful of deaths were recorded in the Great Fire of London in 1666, even though it "
     "destroyed about 13,000 homes.", "History · 1666"),
    ("The Library of Alexandria wasn't lost in one great fire. It declined over centuries.",
     "History"),
    ("In the 1830s ketchup was sold in the US as medicine, in pill form.", "Food · 1830s"),
    ("The oldest recorded joke, from Sumer around 1900 BC, is a fart joke.",
     "Culture · c. 1900 BC"),
]

# Opens every long break: a screen break for your body, not just your brain.
BODY = [
    "Look at something 20 feet away for 20 seconds. Your eyes have been focused at arm's length for an hour.",
    "Stand up and roll your shoulders back five times.",
    "Get a glass of water. Drink all of it before you sit back down.",
    "Stand, reach both arms up as high as you can, and hold it for ten seconds.",
    "Walk to another room and back. Movement clears the head faster than scrolling.",
    "Close your eyes and take five slow breaths, in through the nose, out through the mouth.",
    "Drop your chin to your chest and slowly roll your neck side to side.",
    "Look out of a window for a minute. Far-away focus is rest for your eyes.",
    "Make wudu. Cold water on the face resets you better than coffee.",
]

GREETINGS = [
    "Nice session, {name}.",
    "Well done, {name}.",
    "Breathe, {name}.",
    "Good work, {name}.",
    "Take five, {name}.",
    "You showed up, {name}. That counts.",
]

FACT_GREETINGS = ["Did you know, {name}?", "Here\u2019s one for you, {name}:", "Random fact, {name}:"]

DEFAULT_HINT = "Look away, stand up, drink some water."


def _pool(c: dict) -> list:
    mode = c.get("message_mode") or "mix"
    if mode == "off":
        return []
    if mode == "mix":
        kinds = set(c.get("message_types") or []) | {"custom"}
    else:
        kinds = {mode}
    pool = []
    if "inspiration" in kinds:
        pool += [("inspiration", t, s) for t, s in INSPIRATION]
    if "islamic" in kinds:
        pool += [("islamic",) + tuple(m) for m in ISLAMIC]
    if "roast" in kinds:
        pool += [("roast", t, "") for t in ROASTS]
    if "facts" in kinds:
        pool += [("facts", t, s) for t, s in FACTS]
    for line in (c.get("custom_messages") or []) if "custom" in kinds else []:
        if isinstance(line, str) and line.strip():
            pool.append(("custom", line.strip(), ""))
    return pool


class Picker:
    """Picks a message per break, alternating kinds and not repeating recent ones."""

    def __init__(self) -> None:
        self.recent: list = []
        self.last_kind = ""

    def pick(self, c: dict) -> dict | None:
        pool = _pool(c)
        if not pool:
            return None
        # Rotate between kinds so it feels like a real mix.
        kinds = sorted({m[0] for m in pool})
        if len(kinds) > 1 and self.last_kind in kinds:
            kinds.remove(self.last_kind)
        kind = random.choice(kinds)
        options = [m for m in pool if m[0] == kind and m[1] not in self.recent]
        if not options:
            options = [m for m in pool if m[0] == kind]
        kind, text, source, *rest = random.choice(options)
        arabic = rest[0] if rest else ""
        self.last_kind = kind
        self.recent = (self.recent + [text])[-40:]
        if kind == "roast":
            greeting = ""
        elif kind == "facts":
            greeting = random.choice(FACT_GREETINGS)
        else:
            greeting = random.choice(GREETINGS)
        return {"kind": kind, "text": text, "source": source, "greeting": greeting, "arabic": arabic}

    def body(self) -> dict:
        """A get-up-and-move prompt, used to open long breaks."""
        options = [t for t in BODY if t not in self.recent] or BODY
        text = random.choice(options)
        self.recent = (self.recent + [text])[-40:]
        return {"kind": "body", "text": text, "source": "", "greeting": "", "arabic": ""}


def render(msg: dict | None, name: str) -> dict:
    """Fill in the name. Returns text for the break screen."""
    who = (name or "").strip() or "friend"
    if not msg:
        return {"kind": "", "greeting": "", "text": DEFAULT_HINT, "source": ""}
    fill = lambda s: (s or "").replace("{name}", who)  # noqa: E731
    if (name or "").strip():
        greeting = fill(msg.get("greeting"))
    elif msg.get("kind") == "facts":
        greeting = "Did you know?"
    else:
        greeting = ""
    text = fill(msg.get("text"))
    return {
        "kind": msg.get("kind", ""),
        "greeting": greeting,
        "text": text[:1].upper() + text[1:],
        "source": msg.get("source", ""),
        "arabic": msg.get("arabic", ""),
    }
