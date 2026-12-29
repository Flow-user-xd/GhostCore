// The dashboard in Hindi (Settings, "Look, language and keys").  Without that choice nothing in this file does anything.
// The page is written in English (app.js); while it is shown in Hindi, every text that appears is looked up here and replaced.  A text that is not here stays English: many longer messages do, and the advice after a check.
// tests/test_hindi.py finds entries whose English text no longer exists.
(function (root) {
  // The whole text of one place on the page -> Hindi.
  const TEXTS = {
    // the frame of the page
    'Profiles': 'प्रोफ़ाइलें', 'Proxies': 'प्रॉक्सी', 'Settings': 'सेटिंग', 'Browser engine': 'ब्राउज़र इंजन', 'Ready': 'तैयार', 'Switch version': 'वर्ज़न बदलें', 'Main': 'मुख्य मेन्यू',
    'Quick random profile': 'झटपट रैंडम प्रोफ़ाइल', 'New profile': 'नई प्रोफ़ाइल', 'Create many': 'कई एक साथ बनाएँ', 'Create many…': 'कई एक साथ बनाएँ…', 'More actions': 'और काम',
    'Every profile opens as its own isolated browser, with its own fingerprint, proxy and session.': 'हर प्रोफ़ाइल अपने अलग ब्राउज़र में खुलती है: अपनी पहचान, अपनी प्रॉक्सी और अपने लॉगिन के साथ।',
    'Create one profile with random but realistic settings': 'रैंडम पर असली जैसी सेटिंग वाली एक प्रोफ़ाइल बनाएँ', 'Create many profiles in one go': 'एक ही बार में कई प्रोफ़ाइलें बनाएँ',
    'Search by name, group, note, tag or proxy': 'नाम, ग्रुप, नोट, टैग या प्रॉक्सी से खोजें', 'Search profiles': 'प्रोफ़ाइलें खोजें', 'Show a group': 'कोई ग्रुप दिखाएँ', 'Order of the list': 'सूची का क्रम',
    'All groups': 'सभी ग्रुप', 'Without a group': 'बिना ग्रुप', 'New ones on top': 'नई सबसे ऊपर', 'Last used first': 'हाल में इस्तेमाल हुई पहले', 'By name': 'नाम से', 'By group': 'ग्रुप से',
    'Profile': 'प्रोफ़ाइल', 'System': 'सिस्टम', 'Proxy': 'प्रॉक्सी', 'Status': 'स्थिति', 'Actions': 'काम', 'Select all shown profiles': 'दिखाई गई सभी प्रोफ़ाइलें चुनें',
    'Profile ID: click to select it, then copy': 'प्रोफ़ाइल ID: क्लिक करके चुनें, फिर कॉपी करें', 'Show this group alone': 'सिर्फ़ यही ग्रुप दिखाएँ',
    'WebRTC · Public IP only': 'WebRTC · सिर्फ़ पब्लिक IP', 'WebRTC · Engine default': 'WebRTC · इंजन का डिफ़ॉल्ट', 'Direct connection (no proxy)': 'सीधा कनेक्शन (बिना प्रॉक्सी)',
    'Not started': 'नहीं खुली', 'Waiting for you': 'आपके जवाब का इंतज़ार', 'Running': 'चल रही है', 'Stopped': 'बंद', 'Starting…': 'खुल रही है…', 'Encrypting…': 'एन्क्रिप्ट हो रही है…', 'never used': 'अब तक इस्तेमाल नहीं हुई', 'used just now': 'अभी इस्तेमाल हुई', 'used yesterday': 'कल इस्तेमाल हुई',
    'Launch': 'खोलें', 'Edit': 'बदलें', 'Stop': 'बंद करें', 'Start anyway': 'फिर भी खोलें', 'Show window': 'विंडो दिखाएँ', 'Lay its window over the others': 'इसकी विंडो सबसे ऊपर लाएँ',
    'Throw-away': 'एक बार की', 'Without pictures': 'बिना तस्वीरों के', 'Password': 'पासवर्ड', 'Erased with everything in it when its browser is closed. To keep it: ⋯, Keep this profile.': 'ब्राउज़र बंद होते ही सब कुछ समेत मिटा दी जाती है। रखने के लिए: ⋯, "यह प्रोफ़ाइल रखें"।',
    'This profile leaves these out to save paid traffic. Change it in Edit.': 'डेटा का ख़र्च बचाने के लिए यह प्रोफ़ाइल इन्हें नहीं लाती। "बदलें" में बदला जा सकता है।',
    'Speed:': 'रफ़्तार:', 'Click to switch': 'बदलने के लिए क्लिक करें', 'Click to change rabbit companion speed': 'ख़रगोश की रफ़्तार बदलने के लिए क्लिक करें', 'Close this message': 'यह संदेश बंद करें',
    // the menu
    'Throw-away profile…': 'एक बार की प्रोफ़ाइल…', 'Templates…': 'टेम्पलेट…', 'Extensions…': 'एक्सटेंशन…', 'Timetable…': 'समय-सारणी…', 'Arrange the open windows…': 'खुली विंडो सजाएँ…', 'Back up all profiles…': 'सभी प्रोफ़ाइलों का बैकअप…',
    'Restore from a backup file…': 'बैकअप फ़ाइल से वापस लाएँ…', 'Bring in a profile from another PC…': 'दूसरे PC से प्रोफ़ाइल लाएँ…', 'Profiles from a list…': 'सूची से प्रोफ़ाइलें…', 'Recycle bin…': 'रीसायकल बिन…', 'Left-over browser data…': 'बचा हुआ ब्राउज़र डेटा…',
    'For one visit: it is erased when its browser is closed': 'एक बार के लिए: ब्राउज़र बंद होते ही मिट जाती है', 'What new profiles have in common, typed once': 'नई प्रोफ़ाइलों में जो एक जैसा हो, एक ही बार लिखें',
    'Added once, for as many profiles as you like': 'एक बार जोड़ें, जितनी चाहें उतनी प्रोफ़ाइलों के लिए', 'Open and close profiles by the clock': 'घड़ी के हिसाब से प्रोफ़ाइलें खोलें और बंद करें', 'Side by side, one behind the other, or into the taskbar': 'साथ-साथ, एक के पीछे एक, या टास्कबार में',
    'Save the settings of all profiles in one file': 'सभी प्रोफ़ाइलों की सेटिंग एक फ़ाइल में सेव करें', 'Restore profiles from a JSON backup file': 'JSON बैकअप फ़ाइल से प्रोफ़ाइलें वापस लाएँ', 'A file that was made with "Take to another PC"': '"दूसरे PC पर ले जाएँ" से बनी फ़ाइल',
    'CSV or Excel, also from AdsPower, GoLogin and others': 'CSV या Excel, AdsPower, GoLogin आदि से भी', 'Deleted profiles: bring them back, or erase them for good': 'हटाई गई प्रोफ़ाइलें: वापस लाएँ, या हमेशा के लिए मिटाएँ',
    'Cookies, logins and history of profiles that were deleted': 'हटाई गई प्रोफ़ाइलों की कुकीज़, लॉगिन और इतिहास',
    // one profile's menu
    'Cookies': 'कुकीज़', 'Command line (CLI)': 'कमांड लाइन (CLI)', 'Profile summary': 'प्रोफ़ाइल का सार', 'Check this profile…': 'इस प्रोफ़ाइल की जाँच करें…', 'Group and note…': 'ग्रुप और नोट…', 'New address of its proxy': 'इसकी प्रॉक्सी का नया पता',
    'Use another proxy…': 'दूसरी प्रॉक्सी लगाएँ…', 'Make a template of it…': 'इससे टेम्पलेट बनाएँ…', 'Take to another PC…': 'दूसरे PC पर ले जाएँ…', 'Delete profile…': 'प्रोफ़ाइल हटाएँ…', 'Keep this profile': 'यह प्रोफ़ाइल रखें', 'Set a password…': 'पासवर्ड लगाएँ…', 'Its password…': 'इसका पासवर्ड…',
    // several profiles
    'Run': 'खोलें', 'Assign proxy…': 'प्रॉक्सी दें…', 'Group…': 'ग्रुप…', 'Clone': 'नक़ल बनाएँ', 'New fingerprint…': 'नई पहचान…', 'Delete…': 'हटाएँ…', 'Clear selection': 'चुनाव हटाएँ', 'Actions for the selected profiles': 'चुनी गई प्रोफ़ाइलों के लिए काम',
    'Make another machine out of each selected profile': 'चुनी गई हर प्रोफ़ाइल को एक दूसरा PC बनाएँ',
    // the editor
    '1. Basics': '1. बुनियादी', '2. Hardware': '2. हार्डवेयर', '3. Network and location': '3. नेटवर्क और जगह', '4. Extensions': '4. एक्सटेंशन', 'Profile settings': 'प्रोफ़ाइल की सेटिंग',
    '⚙ Advanced: allow choices this PC cannot really have': '⚙ एडवांस्ड: वे विकल्प भी, जो इस PC में असल में नहीं हो सकते', 'More threads than this PC has': 'इस PC से ज़्यादा थ्रेड', 'Another memory size': 'अलग मेमोरी', "A smaller screen than this PC's": 'इस PC से छोटी स्क्रीन',
    '✓ With the current choices nothing here goes beyond this PC.': '✓ अभी के विकल्पों में कुछ भी इस PC से बाहर नहीं है।', '-- Choose a machine (fills GPU, CPU threads, RAM, screen and system together) --': '-- कोई PC चुनें (GPU, CPU थ्रेड, रैम, स्क्रीन और सिस्टम साथ में भर जाते हैं) --',
    'Every choice below is limited to what the chosen graphics card really comes with and to what this PC can honestly claim. Greyed-out entries say why.': 'नीचे सिर्फ़ वही विकल्प हैं जो चुने गए ग्राफ़िक्स कार्ड के साथ सच में आते हैं और जो यह PC ईमानदारी से दिखा सकता है। धुँधले विकल्प बताते हैं कि क्यों नहीं।',
    'Profile Name': 'प्रोफ़ाइल का नाम', 'Operating System': 'ऑपरेटिंग सिस्टम', 'Group (optional)': 'ग्रुप (ज़रूरी नहीं)', 'Note (optional, only for you; not for passwords)': 'नोट (ज़रूरी नहीं, सिर्फ़ आपके लिए; पासवर्ड न लिखें)', 'Start page (optional)': 'शुरुआती पेज (ज़रूरी नहीं)',
    'A customer, a shop …': 'कोई ग्राहक, कोई दुकान …', 'https://… opens when the profile starts; empty = blank page': 'https://… प्रोफ़ाइल खुलते ही खुलता है; ख़ाली = ख़ाली पेज', 'Keep the browser cache between starts': 'ब्राउज़र का कैश अगली बार के लिए रखें',
    'Leave out, to save paid traffic': 'डेटा का ख़र्च बचाने के लिए न लाएँ', 'Pictures': 'तस्वीरें', 'Video': 'वीडियो', 'Advertising': 'विज्ञापन', 'What is left out is never asked for. A website can notice that, and without pictures many captchas cannot be solved.': 'जो छोड़ा गया, वह माँगा ही नहीं जाता। वेबसाइट यह भाँप सकती है, और तस्वीरों के बिना कई कैप्चा हल नहीं होते।',
    'Automation port, for scripts (Playwright, Puppeteer)': 'ऑटोमेशन पोर्ट, स्क्रिप्ट के लिए (Playwright, Puppeteer)', 'Screen (physical panel)': 'स्क्रीन (असली पैनल)', 'CPU Threads': 'CPU थ्रेड', "RAM Memory (this PC's size)": 'रैम (इस PC जितनी)', '🎮 Graphics card (WebGL / WebGPU)': '🎮 ग्राफ़िक्स कार्ड (WebGL / WebGPU)',
    'WebGL Vendor (follows the card)': 'WebGL Vendor (कार्ड के हिसाब से)', 'WebGL Renderer (the exact string Chrome prints for this card)': 'WebGL Renderer (इस कार्ड के लिए Chrome जो लिखता है, ठीक वही)', '🎨 Canvas and sound': '🎨 कैनवस और आवाज़',
    "This profile's own (recommended)": 'इस प्रोफ़ाइल का अपना (बेहतर)', "This PC's own, without noise": 'इस PC का अपना, बिना बदलाव के', "This profile's own": 'इस प्रोफ़ाइल का अपना', 'Without noise': 'बिना बदलाव के', 'Websites draw a hidden picture and play a sound nobody hears to recognise a PC.': 'PC को पहचानने के लिए वेबसाइटें एक छिपी तस्वीर बनाती हैं और एक ऐसी आवाज़ बजाती हैं जो किसी को सुनाई नहीं देती।',
    '🌐 Network Proxy & Authentication': '🌐 प्रॉक्सी और उसका लॉगिन', '⚡ Use first working proxy': '⚡ पहली चालू प्रॉक्सी लें', '⚡ Test Proxy Connection': '⚡ प्रॉक्सी जाँचें', '⚡ Select Proxy From Saved Proxy Pool': '⚡ सेव की हुई प्रॉक्सी में से चुनें', '-- Choose Saved Proxy from Pool (Auto-fills inputs below) --': '-- सेव की हुई प्रॉक्सी चुनें (नीचे के ख़ाने अपने आप भर जाते हैं) --',
    'Picks the first saved proxy that answered its last test': 'सेव की हुई पहली प्रॉक्सी लेता है जो पिछली जाँच में चली थी', 'Protocol': 'प्रोटोकॉल', 'IP / Hostname Address': 'IP या होस्ट का नाम', 'Port': 'पोर्ट', 'Username (Auth)': 'यूज़रनेम', 'Password (Auth)': 'पासवर्ड', 'User': 'यूज़र', 'Saved, not shown': 'सेव है, दिखाया नहीं जाता', 'Show': 'दिखाएँ', 'Hide': 'छिपाएँ',
    'Engine default': 'इंजन का डिफ़ॉल्ट', 'Public IP only': 'सिर्फ़ पब्लिक IP', 'Disable WebRTC': 'WebRTC बंद', 'With a proxy GhostCore always blocks UDP that would skip the proxy, whatever is chosen here.': 'प्रॉक्सी होने पर GhostCore वह UDP हमेशा रोकता है जो प्रॉक्सी को छोड़कर जाता, यहाँ चाहे कुछ भी चुना हो।',
    'Encrypted only': 'सिर्फ़ एन्क्रिप्टेड', 'Many proxies that are sold as HTTPS are plain HTTP ones, and your login then travels unencrypted. With this GhostCore uses the proxy encrypted or not at all.': 'HTTPS कहकर बेची गई कई प्रॉक्सी असल में सादी HTTP होती हैं, और तब आपका लॉगिन बिना एन्क्रिप्शन के जाता है। इसे चुनने पर GhostCore प्रॉक्सी को एन्क्रिप्टेड ही इस्तेमाल करता है, या बिल्कुल नहीं।',
    'Pages may open private addresses': 'पेज निजी पते खोल सकते हैं', '📍 Location and language': '📍 जगह और भाषा', 'Match to the proxy automatically': 'प्रॉक्सी के हिसाब से अपने आप', 'On: location and languages are looked up through the proxy each time this profile starts. Turn this off to type your own.': 'चालू: हर बार खुलने पर जगह और भाषाएँ प्रॉक्सी से पता की जाती हैं। अपनी लिखने के लिए इसे बंद करें।',
    'Latitude': 'अक्षांश', 'Longitude': 'देशांतर', 'Languages (Accept-Language), first one wins': 'भाषाएँ (Accept-Language), पहली सबसे अहम', '🧩 Extensions': '🧩 एक्सटेंशन', "No extensions added. GhostCore's own protection is always loaded.": 'कोई एक्सटेंशन नहीं जोड़ा गया। GhostCore की अपनी सुरक्षा हमेशा चलती है।',
    '➕ Add Extension': '➕ एक्सटेंशन जोड़ें', 'Link to the Chrome Web Store, or a path on this PC': 'Chrome Web Store का लिंक, या इस PC पर पाथ', '🎙️ Microphone, speakers, webcam:': '🎙️ माइक, स्पीकर, वेबकैम:', "this PC's own (not changed)": 'इस PC के अपने (बदले नहीं जाते)', 'Graphics card name:': 'ग्राफ़िक्स कार्ड का नाम:',
    "the one you chose; its limits stay this PC's": 'जो आपने चुना; सीमाएँ इस PC की ही रहती हैं', '🎨 Canvas and sound:': '🎨 कैनवस और आवाज़:', "this profile's own": 'इस प्रोफ़ाइल का अपना', '👯 Clone Profile (Specs Only)': '👯 नक़ल बनाएँ (सिर्फ़ सेटिंग)', '🎲 Randomize Fingerprint': '🎲 पहचान रैंडम करें',
    'Cancel': 'रद्द करें', 'Save Profile Configuration': 'प्रोफ़ाइल सेव करें', 'Save': 'सेव करें', 'Close': 'बंद करें', 'Delete': 'हटाएँ', 'Later': 'बाद में', 'Reset': 'शुरू से', 'Change…': 'बदलें…', 'Remove…': 'हटाएँ…',
    // cookies
    'No cookies yet': 'अभी कोई कुकी नहीं', 'Websites put cookies here when you open them, or you import some.': 'वेबसाइट खोलने पर वह यहाँ कुकीज़ रखती है, या आप ख़ुद ला सकते हैं।', 'Websites': 'वेबसाइटें', 'Websites with cookies': 'कुकीज़ वाली वेबसाइटें', 'Search a website': 'वेबसाइट खोजें', 'Export all': 'सब एक्सपोर्ट करें', 'Delete all…': 'सब हटाएँ…',
    'Tick websites to export or delete only theirs.': 'सिर्फ़ कुछ की कुकीज़ एक्सपोर्ट करने या हटाने के लिए वेबसाइटें चुनें।', 'Import': 'इम्पोर्ट', 'Import cookies': 'कुकीज़ इम्पोर्ट करें', 'Drop a file here, or': 'फ़ाइल यहाँ छोड़ें, या', 'choose one': 'एक चुनें', 'Choose a cookie file': 'कुकी फ़ाइल चुनें', 'Paste': 'पेस्ट करें', 'Or paste the cookies': 'या कुकीज़ पेस्ट करें', 'Empty the box': 'ख़ाना ख़ाली करें',
    'What happens to the cookies that are there': 'जो कुकीज़ पहले से हैं उनका क्या हो', 'Add them': 'जोड़ें', 'One with the same name is replaced, everything else stays.': 'उसी नाम वाली बदल जाती है, बाक़ी सब रहता है।', 'Replace the cookies of these websites': 'इन वेबसाइटों की कुकीज़ बदलें',
    'For a login from another browser: the older cookies of the websites in the file go, other websites stay as they are.': 'दूसरे ब्राउज़र के लॉगिन के लिए: फ़ाइल वाली वेबसाइटों की पुरानी कुकीज़ हट जाती हैं, बाक़ी वेबसाइटें वैसी ही रहती हैं।', 'Replace all cookies of the profile': 'प्रोफ़ाइल की सारी कुकीज़ बदलें', 'Every other website is logged out.': 'बाक़ी हर वेबसाइट से लॉगआउट हो जाता है।',
    // templates, extensions, many, timetable
    'Templates for new profiles': 'नई प्रोफ़ाइलों के लिए टेम्पलेट', 'New template…': 'नया टेम्पलेट…', 'What a group of profiles has in common, typed once: kind of PC, country of the proxy, start page, extensions. Each new profile still becomes a PC of its own.': 'प्रोफ़ाइलों के एक समूह में जो एक जैसा है, एक ही बार लिखें: PC का प्रकार, प्रॉक्सी का देश, शुरुआती पेज, एक्सटेंशन। हर नई प्रोफ़ाइल फिर भी एक अलग PC बनती है।',
    'Extensions': 'एक्सटेंशन', 'Look at it': 'देखें', "No extensions yet. GhostCore's own protection is in every profile anyway.": 'अभी कोई एक्सटेंशन नहीं। GhostCore की अपनी सुरक्षा हर प्रोफ़ाइल में वैसे भी है।', 'Look for newer versions of all': 'सबके नए वर्ज़न देखें', 'Newer version?': 'नया वर्ज़न?', 'Get it from the Web Store': 'Web Store से लाएँ', 'Profiles…': 'प्रोफ़ाइलें…',
    'Bulk Profile Generator': 'एक साथ कई प्रोफ़ाइलें', 'Instantly create 1–50 genuine desktop profiles with authentic hardware specs': 'असली हार्डवेयर वाली 1–50 प्रोफ़ाइलें एक साथ बनाएँ', 'Number of Profiles': 'कितनी प्रोफ़ाइलें', 'Hardware Category Group': 'किस तरह के PC', 'Proxy Assignment Strategy': 'प्रॉक्सी कैसे बाँटी जाए', 'Direct Connection (No Proxy)': 'सीधा कनेक्शन (बिना प्रॉक्सी)',
    'All new profiles go into this group': 'सभी नई प्रोफ़ाइलें इस ग्रुप में जाती हैं', 'Paste Custom Proxies List (Round-Robin)': 'अपनी प्रॉक्सी सूची पेस्ट करें (बारी-बारी से)', 'Paste proxies, one per line (ip:port:user:pass, user:pass@ip:port or socks5://…):': 'प्रॉक्सी पेस्ट करें, हर लाइन में एक (ip:port:user:pass, user:pass@ip:port या socks5://…):', '⚡ Generate Profiles': '⚡ प्रोफ़ाइलें बनाएँ',
    'They go into the recycle bin with everything: settings, cookies and logins. For 30 days you can bring them back (⋯, Recycle bin).': 'वे सेटिंग, कुकीज़ और लॉगिन समेत रीसायकल बिन में जाती हैं। 30 दिन तक वापस लाई जा सकती हैं (⋯, रीसायकल बिन)।', 'One browser is open and will be closed.': 'एक ब्राउज़र खुला है, वह बंद हो जाएगा।',
    'Erase them for good now, with everything their browsers stored: cookies, logins, history. This cannot be undone.': 'अभी हमेशा के लिए मिटा दें, ब्राउज़र में सेव सब कुछ समेत: कुकीज़, लॉगिन, इतिहास। इसे वापस नहीं किया जा सकता।', 'Delete this template?': 'यह टेम्पलेट हटाएँ?', 'Recycle bin': 'रीसायकल बिन', 'Left-over browser data': 'बचा हुआ ब्राउज़र डेटा', 'Arrange the open windows': 'खुली विंडो सजाएँ', 'Throw-away profile': 'एक बार की प्रोफ़ाइल',
    'Timetable': 'समय-सारणी', 'No entries yet.': 'अभी कुछ नहीं है।', 'New entry…': 'नई एंट्री…', 'Opens profiles by the clock, and closes them again. It works while GhostCore runs, also when this page is closed.': 'घड़ी के हिसाब से प्रोफ़ाइलें खोलता है और फिर बंद करता है। यह तब तक चलता है जब तक GhostCore चल रहा है, चाहे यह पेज बंद हो।',
    // find a command, command line, check, engine
    'Bring the open window forward': 'खुली विंडो सामने लाएँ', 'Go to Profiles': 'प्रोफ़ाइलों पर जाएँ', 'Go to Proxies': 'प्रॉक्सी पर जाएँ', 'Go to Settings': 'सेटिंग पर जाएँ', 'Dark look': 'गहरा रूप', 'Light look': 'हल्का रूप', 'Keys…': 'कुंजियाँ…', 'Keys': 'कुंजियाँ', 'Find a profile or a command': 'प्रोफ़ाइल या काम खोजें', 'Name of a profile, or a command': 'प्रोफ़ाइल का नाम, या कोई काम', 'Found': 'मिला', 'Nothing found.': 'कुछ नहीं मिला।', 'open: show its window': 'खुली है: विंडो दिखाएँ', 'launch': 'खोलें',
    'launches a profile, or shows its window when it is open.': 'प्रोफ़ाइल खोलता है, या खुली हो तो उसकी विंडो दिखाता है।', 'edits it.': 'उसे बदलता है।',
    'Start from the command line': 'कमांड लाइन से खोलें', 'Start command': 'खोलने का कमांड', 'Command Prompt (CMD)': 'कमांड प्रॉम्प्ट (CMD)', 'Download as .bat file': '.bat फ़ाइल डाउनलोड करें', 'Copy to clipboard': 'कॉपी करें', 'This proxy needs a login. Started this way the browser asks for the user name and password in a window.': 'इस प्रॉक्सी को लॉगिन चाहिए। ऐसे खोलने पर ब्राउज़र यूज़रनेम और पासवर्ड एक विंडो में पूछता है।',
    'Start the check': 'जाँच शुरू करें', 'Close the check': 'जाँच बंद करें', 'GhostCore opens this profile once and compares it with an ordinary browser on this PC: what does a website that looks closely find out?': 'GhostCore यह प्रोफ़ाइल एक बार खोलता है और इस PC के साधारण ब्राउज़र से मिलाता है: ध्यान से देखने वाली वेबसाइट को क्या पता चलता है?',
    'Browser windows open and close by themselves, maybe behind this one. Please leave them alone. It takes about half a minute.': 'ब्राउज़र की विंडो अपने आप खुलती और बंद होती हैं, शायद इस विंडो के पीछे। कृपया उन्हें न छेड़ें। लगभग आधा मिनट लगता है।', 'The profile starts in an empty folder. Its cookies, logins and tabs are not touched, and it may stay open.': 'प्रोफ़ाइल एक ख़ाली फ़ोल्डर में खुलती है। उसकी कुकीज़, लॉगिन और टैब को छुआ नहीं जाता, और वह खुली रह सकती है।',
    'No website is opened, all test pages come from this PC.': 'कोई वेबसाइट नहीं खोली जाती, जाँच के सभी पेज इसी PC से आते हैं।', 'Chromium Browser Core Setup': 'ब्राउज़र इंजन', 'Portable ungoogled-chromium from its official releases on GitHub. The engine you have now is kept, so you can go back.': 'GitHub की आधिकारिक रिलीज़ से पोर्टेबल ungoogled-chromium। अभी वाला इंजन रखा जाता है, ताकि आप वापस जा सकें।',
    'Select one of the latest 3 portable Chromium releases to install:': 'सबसे नई 3 रिलीज़ में से एक चुनें:', 'INSTALLED': 'इंस्टॉल है', 'GitHub could not be reached. This is the list that came with GhostCore; there may be newer versions.': 'GitHub से संपर्क नहीं हो सका। यह GhostCore के साथ आई सूची है; नए वर्ज़न हो सकते हैं।', 'Advanced Options': 'और विकल्प', 'Show all versions for a series': 'किसी सीरीज़ के सभी वर्ज़न दिखाएँ',
    'Select a major release (e.g. 158)': 'सीरीज़ चुनें (जैसे 158)', 'Fetch Versions': 'वर्ज़न लाएँ', 'Enter a specific version string': 'कोई ख़ास वर्ज़न लिखें', 'For example 151.0.7922.173': 'जैसे 151.0.7922.173', 'Fetch': 'लाएँ', 'Select a Version First': 'पहले वर्ज़न चुनें', 'Install browser engine': 'ब्राउज़र इंजन इंस्टॉल करें', 'Go back to the previous engine': 'पिछले इंजन पर वापस जाएँ',
    // proxies
    'Add proxies, check that they work, then choose one for each profile.': 'प्रॉक्सी जोड़ें, जाँचें कि वे चलती हैं, फिर हर प्रोफ़ाइल के लिए एक चुनें।', 'Test all proxies': 'सभी प्रॉक्सी जाँचें', 'Logs in to every proxy, opens a website through it and looks up where it comes out': 'हर प्रॉक्सी में लॉगिन करता है, उससे एक वेबसाइट खोलता है और देखता है कि वह कहाँ निकलती है',
    'total ·': 'कुल ·', 'working ·': 'चालू ·', 'not working': 'बंद', 'Import .txt file': '.txt फ़ाइल लाएँ', 'Export': 'एक्सपोर्ट', 'Clean up': 'सफ़ाई', 'Add proxies': 'प्रॉक्सी जोड़ें', 'One per line. Formats:': 'हर लाइन में एक। ऐसे लिखें:', 'Paste proxies, one per line': 'प्रॉक्सी पेस्ट करें, हर लाइन में एक', 'Fill the form below from the first line': 'पहली लाइन से नीचे का फ़ॉर्म भरें',
    'Copies the first pasted line into the one-by-one form below': 'पेस्ट की गई पहली लाइन को नीचे के फ़ॉर्म में डालता है', 'Add one proxy by hand': 'एक प्रॉक्सी ख़ुद लिखकर जोड़ें', 'IP address or host': 'IP या होस्ट', 'Username (optional)': 'यूज़रनेम (ज़रूरी नहीं)', 'Password (optional)': 'पासवर्ड (ज़रूरी नहीं)', 'Username': 'यूज़रनेम', 'Save proxy': 'प्रॉक्सी सेव करें',
    'Search by label, IP, country, network or user': 'नाम, IP, देश, नेटवर्क या यूज़र से खोजें', 'Search proxies': 'प्रॉक्सी खोजें', 'Order of the proxies': 'प्रॉक्सी का क्रम', 'As they were added': 'जोड़ने के क्रम में', 'Fastest first': 'सबसे तेज़ पहले', 'By country': 'देश से', 'By label': 'नाम से', 'Show one group of proxies': 'प्रॉक्सी का एक ग्रुप दिखाएँ', 'Show proxies by status': 'स्थिति से दिखाएँ', 'Show proxies by protocol': 'प्रोटोकॉल से दिखाएँ',
    'All types': 'सभी प्रकार', 'Showing': 'दिखाई गईं', 'Type and address': 'प्रकार और पता', 'Login': 'लॉगिन', 'Location and speed': 'जगह और रफ़्तार', 'Traffic': 'डेटा', 'Hosting company': 'होस्टिंग कंपनी', 'Internet provider': 'इंटरनेट कंपनी', 'New address': 'नया पता', 'Test': 'जाँचें', 'Click to switch type: SOCKS5 or HTTP (a test finds the right one by itself)': 'प्रकार बदलने के लिए क्लिक करें: SOCKS5 या HTTP (जाँच सही वाला ख़ुद ढूँढ लेती है)',
    'GhostCore talks to this proxy encrypted or not at all': 'GhostCore इस प्रॉक्सी से एन्क्रिप्टेड ही बात करता है, या बिल्कुल नहीं', 'Opens the link your seller gave you for this': 'इसके लिए विक्रेता का दिया लिंक खोलता है', 'Edit the proxy': 'प्रॉक्सी बदलें', 'Label (only for you)': 'नाम (सिर्फ़ आपके लिए)', 'Group': 'ग्रुप', 'Address': 'पता', 'Type': 'प्रकार', 'User name': 'यूज़रनेम',
    'Link for a new address (optional)': 'नए पते का लिंक (ज़रूरी नहीं)', 'Forget the saved link': 'सेव किया लिंक हटाएँ', 'for example Berlin, home connection': 'जैसे बर्लिन, घर का कनेक्शन', 'none': 'कोई नहीं', 'Export all proxies (.txt)…': 'सभी प्रॉक्सी एक्सपोर्ट करें (.txt)…', 'Export working proxies only (.txt)…': 'सिर्फ़ चालू प्रॉक्सी एक्सपोर्ट करें (.txt)…', 'Remove proxies that do not work…': 'जो नहीं चलतीं उन्हें हटाएँ…', 'Delete all proxies…': 'सभी प्रॉक्सी हटाएँ…',
    // settings
    'For the whole program. Every change is stored at once.': 'पूरे प्रोग्राम के लिए। हर बदलाव तुरंत सेव होता है।', 'Kill switch': 'किल स्विच', 'Not available': 'उपलब्ध नहीं', 'Turn on…': 'चालू करें…', 'Turn off…': 'बंद करें…', 'Test it now': 'अभी जाँचें', 'Windows asks for administrator rights each time it is turned on or off.': 'चालू या बंद करने पर Windows हर बार एडमिन की अनुमति माँगता है।',
    'Password and lock': 'पासवर्ड और ताला', 'Without one, nothing is asked.': 'इसके बिना कुछ नहीं पूछा जाता।', 'Change the password…': 'पासवर्ड बदलें…', 'Remove it…': 'हटाएँ…', 'Automatic backup': 'अपने आप बैकअप', 'Set it up…': 'सेट करें…', 'Back up now': 'अभी बैकअप लें', 'Tell me when there is a newer browser engine': 'नया ब्राउज़र इंजन आने पर बताएँ', 'Look now': 'अभी देखें',
    'Looks at the list of releases on GitHub twice a day at most, and only while this page is open. Nothing about you or your profiles is sent.': 'दिन में ज़्यादा से ज़्यादा दो बार GitHub की सूची देखता है, और तभी जब यह पेज खुला हो। आपके या आपकी प्रोफ़ाइलों के बारे में कुछ नहीं भेजा जाता।', 'Address of a profile': 'प्रोफ़ाइल का पता (IP)', 'Tell me when a profile comes out somewhere else than last time': 'प्रोफ़ाइल पिछली बार से अलग जगह निकले तो बताएँ',
    'Another country, or another address of a proxy that used to keep one. Only for profiles with a proxy. With a rotating proxy it is said once and not at every start.': 'दूसरा देश, या उस प्रॉक्सी का दूसरा पता जो पहले एक ही रखती थी। सिर्फ़ प्रॉक्सी वाली प्रोफ़ाइलों के लिए। बदलते पते वाली प्रॉक्सी में यह एक ही बार बताया जाता है।', 'Do not open the browser in another country before I say yes': 'दूसरे देश में हो तो मेरी हाँ के बिना ब्राउज़र न खोलें',
    'The start waits, and the profile shows a "Start anyway" button. Helps when an account must never be seen in a second country by accident.': 'प्रोफ़ाइल रुकी रहती है और "फिर भी खोलें" बटन दिखाती है। तब काम आता है जब कोई अकाउंट ग़लती से भी दूसरे देश में नहीं दिखना चाहिए।', 'Tell me when two profiles come out at the same address': 'दो प्रोफ़ाइलें एक ही पते पर निकलें तो बताएँ',
    'Websites can connect profiles that share an address. Switch this off when you share a proxy on purpose.': 'एक ही पते वाली प्रोफ़ाइलों को वेबसाइटें आपस में जोड़ सकती हैं। अगर आप जान-बूझकर प्रॉक्सी साझा करते हैं तो इसे बंद कर दें।', 'Forget the addresses': 'पते भूल जाएँ', 'No address is stored yet.': 'अभी कोई पता सेव नहीं है।', 'Random profiles': 'रैंडम प्रोफ़ाइलें',
    'Use only graphics cards that are related to the one in this PC': 'सिर्फ़ वही ग्राफ़िक्स कार्ड लें जो इस PC वाले के परिवार के हों', 'Access for scripts': 'स्क्रिप्ट के लिए पहुँच', 'New token…': 'नया टोकन…', 'Look, language and keys': 'रूप, भाषा और कुंजियाँ', 'Look': 'रूप', 'Language': 'भाषा', 'Light': 'हल्का', 'Dark': 'गहरा', 'As Windows is set': 'जैसा Windows में है', 'Keys for single letters': 'एक अक्षर वाली कुंजियाँ',
    'N for a new profile, L launches the selected ones, and so on.': 'N से नई प्रोफ़ाइल, L से चुनी हुई खुलती हैं, वग़ैरह।', ', which finds profiles and commands, works anyway.': ' फिर भी चलता है: वह प्रोफ़ाइलें और काम ढूँढता है।', 'Show all keys': 'सभी कुंजियाँ दिखाएँ', 'These are remembered in this browser. In Hindi, some longer messages stay in English.': 'ये इसी ब्राउज़र में याद रहते हैं। कुछ लंबे संदेश अंग्रेज़ी में ही रहते हैं।',
    'Set all counters to zero…': 'सभी गिनती शून्य करें…', 'Nothing has been counted yet.': 'अभी कुछ नहीं गिना गया।', 'End GhostCore': 'GhostCore बंद करें', 'Exit GhostCore…': 'GhostCore से बाहर निकलें…', 'Exit GhostCore?': 'GhostCore से बाहर निकलें?', 'Profiles with a proxy load nothing new until it runs again.': 'जब तक यह फिर से न चले, प्रॉक्सी वाली प्रोफ़ाइलों में कुछ नया नहीं खुलता।', 'Help': 'मदद', 'Copy a report…': 'रिपोर्ट कॉपी करें…', 'You see the text first. Nothing is sent.': 'पहले आप पाठ देखते हैं। कुछ भी भेजा नहीं जाता।',
    "A rule in the Windows Firewall that lets GhostCore's browser talk to this PC only. A profile with a proxy then reaches the internet through GhostCore and its proxy or not at all, and Windows itself sees to that. Profiles without a proxy keep working: they start from a copy of the browser that the rule does not cover.":
      'Windows फ़ायरवॉल का एक नियम, जिससे GhostCore का ब्राउज़र सिर्फ़ इसी PC से बात कर सकता है। तब प्रॉक्सी वाली प्रोफ़ाइल GhostCore और अपनी प्रॉक्सी से ही इंटरनेट तक पहुँचती है, या बिल्कुल नहीं, और इसका ध्यान ख़ुद Windows रखता है। बिना प्रॉक्सी वाली प्रोफ़ाइलें चलती रहती हैं: वे ब्राउज़र की एक ऐसी कॉपी से खुलती हैं जिस पर यह नियम लागू नहीं है।',
    'Everybody who sits at this PC can open GhostCore. With a password it asks first: when it was started, and when nobody has used the dashboard for a while. Open profiles run on.':
      'इस PC पर बैठा कोई भी GhostCore खोल सकता है। पासवर्ड होने पर यह पहले पूछता है: शुरू होने पर, और जब कुछ देर तक किसी ने डैशबोर्ड इस्तेमाल न किया हो। खुली प्रोफ़ाइलें चलती रहती हैं।',
    'GhostCore keeps copies of your lists for two weeks, but on the same disk. With this it also puts an encrypted copy into a folder you choose, whenever something has changed: on a USB drive, on another disk, or in a folder that OneDrive keeps in step. The file holds your profiles, proxies with their passwords, and templates. Cookies and logins are not in it.':
      'GhostCore आपकी सूचियों की कॉपी दो हफ़्ते तक रखता है, पर उसी डिस्क पर। इससे वह हर बदलाव के बाद एक एन्क्रिप्टेड कॉपी आपके चुने फ़ोल्डर में भी रखता है: USB ड्राइव पर, दूसरी डिस्क पर, या OneDrive वाले फ़ोल्डर में। फ़ाइल में आपकी प्रोफ़ाइलें, पासवर्ड समेत प्रॉक्सी और टेम्पलेट होते हैं। कुकीज़ और लॉगिन उसमें नहीं होते।',
    'A profile gives the card another name. What it can do and every picture it draws stay those of the real card. Cards of one family are alike in that, and only their speed differs. Switched off, a random profile can have any card that fits this PC, also one of another maker. Few websites look that closely, but one that does can notice.':
      'प्रोफ़ाइल कार्ड का सिर्फ़ नाम बदलती है। वह क्या कर सकता है और क्या तस्वीर बनाता है, यह असली कार्ड का ही रहता है। एक परिवार के कार्ड इसमें एक जैसे होते हैं, बस रफ़्तार अलग होती है। बंद करने पर रैंडम प्रोफ़ाइल को इस PC से मेल खाता कोई भी कार्ड मिल सकता है, दूसरी कंपनी का भी। इतने ध्यान से कम वेबसाइटें देखती हैं, पर जो देखती है वह भाँप सकती है।',
    'GhostCore counts what goes to and comes from each proxy, because many proxies are paid by the gigabyte. The numbers stand next to each profile and on the Proxies page. Your seller may count a few per cent more.':
      'कई प्रॉक्सी का पैसा गीगाबाइट के हिसाब से लगता है, इसलिए GhostCore गिनता है कि हर प्रॉक्सी से कितना डेटा आया-गया। संख्या हर प्रोफ़ाइल के पास और प्रॉक्सी वाले पेज पर दिखती है। विक्रेता की गिनती कुछ प्रतिशत ज़्यादा हो सकती है।',
    'Something does not work? A report tells whoever helps you which versions you have, what this PC is, how the last check of a profile went and what GhostCore last warned about. Proxy logins, addresses and the names of your profiles are left out.':
      'कुछ काम नहीं कर रहा? रिपोर्ट आपकी मदद करने वाले को बताती है कि आपके पास कौन-से वर्ज़न हैं, यह PC कैसा है, प्रोफ़ाइल की पिछली जाँच कैसी रही और GhostCore ने पिछली बार क्या चेतावनी दी। प्रॉक्सी के लॉगिन, पते और आपकी प्रोफ़ाइलों के नाम उसमें नहीं होते।',
    'GhostCore runs in a window of its own. It ends when that window is closed, or here. Closing this page ends nothing.': 'GhostCore अपनी एक विंडो में चलता है। वह विंडो बंद करने पर, या यहाँ से, बंद होता है। यह पेज बंद करने से कुछ बंद नहीं होता।',
    'Pages load faster and use less paid traffic, as in an ordinary Chrome (at most 256 MB). Off: pictures and scripts are deleted at every start. Cookies and logins stay either way.':
      'पेज जल्दी खुलते हैं और डेटा का ख़र्च कम होता है, जैसे साधारण Chrome में (ज़्यादा से ज़्यादा 256 MB)। बंद: तस्वीरें और स्क्रिप्ट हर बार खुलने पर मिटा दी जाती हैं। कुकीज़ और लॉगिन दोनों में रहते हैं।',
    'Only for a profile that a program is to drive. While it is open, every program on this PC can read its cookies and use its logins through that port. Off: only GhostCore can talk to the browser, over a private line.':
      'सिर्फ़ उस प्रोफ़ाइल के लिए जिसे कोई प्रोग्राम चलाएगा। जब तक वह खुली है, इस PC का हर प्रोग्राम उस पोर्ट से उसकी कुकीज़ पढ़ सकता है और उसके लॉगिन इस्तेमाल कर सकता है। बंद: ब्राउज़र से सिर्फ़ GhostCore बात कर सकता है, एक निजी लाइन पर।',
    'This proxy runs on this PC or in your own network. Through it a website could reach your router and other devices, so GhostCore refuses addresses like 192.168.x.x and localhost. Tick this only if the proxy leads into a network you want to use, for example a tunnel to your office.':
      'यह प्रॉक्सी इसी PC पर या आपके अपने नेटवर्क में चलती है। इससे कोई वेबसाइट आपके राउटर और दूसरे उपकरणों तक पहुँच सकती है, इसलिए GhostCore 192.168.x.x और localhost जैसे पते रोकता है। इसे तभी चुनें जब प्रॉक्सी ऐसे नेटवर्क में ले जाती हो जिसे आप इस्तेमाल करना चाहते हैं, जैसे आपके दफ़्तर की टनल।',
    'Added once, for as many profiles as you like. Paste the address of its page in the Chrome Web Store, or the path of a folder, .crx or .zip on this PC. You see what it may do before it is added.':
      'एक बार जोड़ें, जितनी चाहें उतनी प्रोफ़ाइलों के लिए। Chrome Web Store में उसके पेज का पता, या इस PC पर किसी फ़ोल्डर, .crx या .zip का पाथ पेस्ट करें। जोड़ने से पहले दिखाया जाता है कि वह क्या-क्या कर सकता है।',
    '. Types: SOCKS5, SOCKS4, HTTP, HTTPS': '। प्रकार: SOCKS5, SOCKS4, HTTP, HTTPS', 'Switched off for this start of GhostCore (GHOSTCORE_ENGINE_CHECK=0).': 'GhostCore को इस बार इसके बिना शुरू किया गया है (GHOSTCORE_ENGINE_CHECK=0)।',
    // messages
    'The selected profiles are running already.': 'चुनी गई प्रोफ़ाइलें पहले से चल रही हैं।', 'The recycle bin is empty.': 'रीसायकल बिन ख़ाली है।', 'There is no left-over browser data on this PC.': 'इस PC पर बचा हुआ ब्राउज़र डेटा नहीं है।', 'There is nothing to back up yet.': 'अभी बैकअप के लिए कुछ नहीं है।', 'The token was copied.': 'टोकन कॉपी हो गया।', 'The entry is deleted.': 'एंट्री हटा दी गई।', 'The addresses were forgotten.': 'पते भुला दिए गए।',
    'GhostCore ends now.': 'GhostCore अब बंद हो रहा है।', 'The report was copied.': 'रिपोर्ट कॉपी हो गई।', 'The command was copied.': 'कमांड कॉपी हो गया।', 'There are no proxies to export.': 'एक्सपोर्ट के लिए कोई प्रॉक्सी नहीं है।', 'There are no proxies to test yet.': 'जाँचने के लिए अभी कोई प्रॉक्सी नहीं है।', 'No proxy has passed a test yet. Choose "Test all proxies" first.': 'अभी तक कोई प्रॉक्सी जाँच में पास नहीं हुई। पहले "सभी प्रॉक्सी जाँचें" चुनें।',
    'Saved. The open browser keeps its old settings until you stop and start the profile.': 'सेव हो गया। खुला ब्राउज़र पुरानी सेटिंग रखता है, जब तक आप प्रोफ़ाइल बंद करके फिर न खोलें।', 'Another machine was chosen. Look at it under 2. Hardware; it is stored when you save.': 'दूसरा PC चुना गया। "2. हार्डवेयर" में देखें; सेव करने पर ही रखा जाता है।', 'Close without saving?': 'सेव किए बिना बंद करें?', 'Save it without a proxy?': 'बिना प्रॉक्सी के सेव करें?', 'Start GhostCore again?': 'GhostCore फिर से शुरू करें?', 'Start again': 'फिर से शुरू करें', 'Open the settings': 'सेटिंग खोलें'
  };

  // Texts with a number or a name in them.
  const PATTERNS = [
    [/^(\d+) profiles?$/, m => m[1] + (m[1] === '1' ? ' प्रोफ़ाइल' : ' प्रोफ़ाइलें')],
    [/^(\d+) selected$/, m => m[1] + ' चुनी गईं'],
    [/^(All|Working|Not working|Without a group) \((\d+)\)$/, m => ({ 'All': 'सभी', 'Working': 'चालू', 'Not working': 'बंद', 'Without a group': 'बिना ग्रुप' })[m[1]] + ' (' + m[2] + ')'],
    [/^(\d+) threads · (.+) GB RAM$/, m => m[1] + ' थ्रेड · ' + m[2] + ' GB रैम'],
    [/^(.+) — needs (\d+)\+ threads, this PC has (\d+)$/, m => m[1] + ' — ' + m[2] + '+ थ्रेड चाहिए, इस PC में ' + m[3] + ' हैं'],
    [/^(.+) — not possible on this PC: needs (\d+) threads, this PC has (\d+)$/, m => m[1] + ' — इस PC पर मुमकिन नहीं: ' + m[2] + ' थ्रेड चाहिए, यहाँ ' + m[3] + ' हैं'],
    [/^(\d+) threads \(this PC\)$/, m => m[1] + ' थ्रेड (यह PC)'],
    [/^(\d+) threads$/, m => m[1] + ' थ्रेड'],
    [/^💻 Quick Hardware Preset \((\d+) real machines, (\d+) possible on this PC\)$/, m => '💻 तैयार PC (' + m[1] + ' असली PC, ' + m[2] + ' इस PC पर मुमकिन)'],
    [/^🌐 User-Agent \(Chrome (\d+), the installed browser; read-only\)$/, m => '🌐 User-Agent (Chrome ' + m[1] + ', इंस्टॉल किया हुआ ब्राउज़र; बदला नहीं जा सकता)'],
    [/^🌟 All machines \(mixed, (\d+)\)$/, m => '🌟 सभी PC (मिले-जुले, ' + m[1] + ')'],
    [/^(Laptops & ultrabooks|Gaming & creator laptops|Desktops & workstations) \((\d+)\)$/, m => ({ L: 'लैपटॉप', G: 'गेमिंग लैपटॉप', D: 'डेस्कटॉप' })[m[1][0]] + ' (' + m[2] + ')'],
    [/^Round-Robin from Saved Proxy Pool \((\d+) available\)$/, m => 'सेव की हुई प्रॉक्सी बारी-बारी से (' + m[1] + ' मौजूद)'],
    [/^A free one of the saved proxies \((\d+) free\)$/, m => 'सेव की हुई कोई ख़ाली प्रॉक्सी (' + m[1] + ' ख़ाली)'],
    [/^(.+) \((\d+) free\)$/, m => m[1] + ' (' + m[2] + ' ख़ाली)'],
    [/^launch · (.+)$/, m => 'खोलें · ' + (say(m[1]) || m[1])],
    [/^used (\d+) (min|days) ago$/, m => m[1] + ({ min: ' मिनट', days: ' दिन' })[m[2]] + ' पहले इस्तेमाल हुई'],
    [/^used at (.+)$/, m => m[1] + ' बजे इस्तेमाल हुई'],
    [/^used ((?:\d|[A-Z]).+)$/, m => m[1] + ' को इस्तेमाल हुई'],
    [/^of (\d+)$/, m => '/ कुल ' + m[1]],
    [/^port (\d+)$/, m => 'पोर्ट ' + m[1]],
    [/^Edit profile: (.*)$/, m => 'प्रोफ़ाइल बदलें: ' + m[1]],
    [/^Cookies of "(.*)"$/, m => '"' + m[1] + '" की कुकीज़'],
    [/^Check: (.*)$/, m => 'जाँच: ' + m[1]],
    [/^Location: (.*)$/, m => 'जगह: ' + m[1]],
    [/^Delete (\d+) profiles\?$/, m => m[1] + ' प्रोफ़ाइलें हटाएँ?'],
    [/^Bring the (\d+) open windows forward$/, m => m[1] + ' खुली विंडो सामने लाएँ'],
    [/^Current Installed Engine: (.*)$/, m => 'अभी इंस्टॉल है: ' + m[1]],
    [/^"(.*)" was not started: (.*)$/, m => '"' + m[1] + '" नहीं खुली: ' + (say(m[2]) || m[2])],
    [/^"(.*)" waits for your yes\. (.*)$/, m => '"' + m[1] + '" आपकी हाँ का इंतज़ार कर रही है। ' + (say(m[2]) || m[2])],
    [/^(Not saved|Not stored|Not deleted|Not added|Not removed|Not restored): (.*)$/, m => ({ 'Not saved': 'सेव नहीं हुआ', 'Not stored': 'सेव नहीं हुआ', 'Not deleted': 'हटाया नहीं गया', 'Not added': 'जोड़ा नहीं गया', 'Not removed': 'हटाया नहीं गया', 'Not restored': 'वापस नहीं लाया गया' })[m[1]] + ': ' + (say(m[2]) || m[2])]
  ];
  // What is only read out or shown while the mouse rests on something.
  const HINTS = [
    [/^Select (.+)$/, m => m[1] + ' चुनें'],
    [/^Proxy for (.+)$/, m => m[1] + ' की प्रॉक्सी'],
    [/^More actions for (.+)$/, m => m[1] + ' के लिए और काम']
  ];

  /** The Hindi for a text, or '' when there is none.  `hint`: it is a title, a label or a placeholder. */
  function say(text, hint) {
    const t = String(text).replace(/\s+/g, ' ').trim();
    if (Object.prototype.hasOwnProperty.call(TEXTS, t)) return TEXTS[t];
    if (t.length > 200 || !/[A-Za-z]{2}/.test(t)) return '';
    for (const [pattern, words] of hint ? HINTS.concat(PATTERNS) : PATTERNS) {
      const m = pattern.exec(t);
      if (m) return words(m);
    }
    return '';
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = { TEXTS, PATTERNS, say };
  if (!root.document) return;

  const KEY = 'ghostcore-language';
  const chosen = () => { try { return localStorage.getItem(KEY) === 'hi' ? 'hi' : 'en'; } catch (e) { return 'en'; } };
  root.GC_LANGUAGE = {
    chosen,
    say: text => (chosen() === 'hi' && say(text)) || text,
    set(language) { try { localStorage.setItem(KEY, language); } catch (e) { return false; } root.location.reload(); return true; }
  };
  if (chosen() !== 'hi') return;

  document.documentElement.lang = 'hi';
  // Names, notes and labels somebody typed, addresses and code stay as they are.  (An <option> without a value would send its text to the server.)
  const LEAVE = 'script, style, textarea, code, pre, kbd, [translate="no"], .gc-wordmark, option:not([value])', HINTED = ['title', 'placeholder', 'aria-label'];
  const text = node => {
    const parent = node.parentElement, words = node.nodeValue;
    if (!parent || !words || !words.trim() || parent.closest(LEAVE)) return;
    const hindi = say(words);
    if (hindi) node.nodeValue = /^\s*/.exec(words)[0] + hindi + /\s*$/.exec(words)[0];
  };
  const hints = element => {
    if (element.closest('[translate="no"]')) return;
    for (const name of HINTED) {
      const words = element.getAttribute(name), hindi = words && say(words, true);
      if (hindi) element.setAttribute(name, hindi);
    }
  };
  const all = node => {
    if (node.nodeType === 3) return text(node);
    if (node.nodeType !== 1) return;
    hints(node);
    for (const e of node.querySelectorAll('[title], [placeholder], [aria-label]')) hints(e);
    const walk = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
    for (let n; (n = walk.nextNode());) text(n);
  };
  new MutationObserver(list => {
    for (const change of list) {
      if (change.type === 'childList') change.addedNodes.forEach(all);
      else if (change.type === 'characterData') text(change.target);
      else hints(change.target);
    }
  }).observe(document.documentElement, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: HINTED });
  all(document.documentElement);
})(typeof window !== 'undefined' ? window : globalThis);
