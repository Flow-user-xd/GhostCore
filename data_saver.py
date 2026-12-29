"""What a profile may leave out to save paid traffic: pictures, video, advertising.  Off unless the person switches it on in the profile.

The browser itself does it, with rules in the extension of the profile (ghostcore_extension/saver_rules.json, written at every start): what a rule names is not asked for at all, so it costs
no traffic.  A website can notice that something is missing, and pictures are needed for many captchas: "Check this profile" and the editor say so.
"""
KINDS = ('images', 'video', 'ads')

# Video that a page puts together itself comes in pieces it asks for like any other data; the ending of the address, or the server it comes from, gives it away.
_VIDEO_FILE = r'^[^?#]*\.(mp4|m4s|m4v|m4a|webm|mpd|m3u8|ts|mov|flv|ogv)([?#]|$)'
_VIDEO_HOSTS = ['googlevideo.com', 'nflxvideo.net', 'ttvnw.net', 'dmcdn.net', 'jwpcdn.com', 'brightcovecdn.com', 'aiv-cdn.net']

# Servers of advertising networks and of the companies that count visitors for them.  Left out on purpose: tag managers, login and payment services, consent windows, map and font servers;
# many pages do not work without those.
_AD_HOSTS = '''
2mdn.net adcolony.com adform.net adgrx.com adhigh.net adition.com adkernel.com adledge.com admanmedia.com admedo.com adnxs.com adnxs-simple.com adotmob.com adpone.com adroll.com adsafeprotected.com
adsrvr.org adsymptotic.com adtarget.com.tr adtechus.com adthrive.com adtng.com advertising.com adxcel-ec2.com adyoulike.com agkn.com amazon-adsystem.com
atdmt.com atwola.com bidr.io bidswitch.net bluekai.com blismedia.com btloader.com carbonads.com casalemedia.com chartbeat.com chartbeat.net clickagy.com
clicktale.net connatix.com contextweb.com contentsquare.net crazyegg.com creativecdn.com criteo.com criteo.net crwdcntrl.net deepintent.com demdex.net districtm.io dotomi.com doubleclick.net
doubleverify.com e-planning.net emxdgt.com everesttech.net exelator.com exoclick.com exosrv.com eyeota.net flashtalking.com freewheel.tv fullstory.com fwmrm.net google-analytics.com
googleadservices.com googlesyndication.com googletagservices.com gumgum.com hotjar.com hotjar.io id5-sync.com imrworldwide.com indexww.com innovid.com inmobi.com inskinad.com
juicyads.com kargo.com krxd.net lijit.com liadm.com liveintent.com lkqd.net loopme.me mathtag.com media.net mediaplex.com mediavine.com mgid.com
mixpanel.com moatads.com mookie1.com mopub.com mouseflow.com mxptint.net narrativ.com nativo.com netmng.com omnitagjs.com onetag-sys.com openx.net
optidigital.com outbrain.com outbrainimg.com permutive.com perfectaudience.com pippio.com popads.net popcash.net postrelease.com propellerads.com pubmatic.com pubmine.com quantcount.com quantserve.com
revcontent.com rfihub.com rlcdn.com rtbhouse.com rubiconproject.com scorecardresearch.com seedtag.com serving-sys.com sharethrough.com simpli.fi
sitescout.com smaato.net smadex.com smartadserver.com smartclip.net sonobi.com spotxchange.com spotx.tv springserve.com stackadapt.com steelhousemedia.com stickyadstv.com
taboola.com taboolasyndication.com tapad.com teads.tv technoratimedia.com telaria.com tremorhub.com tribalfusion.com triplelift.com 3lift.com turn.com tynt.com undertone.com unrulymedia.com
valueclick.net vidoomy.com viglink.com w55c.net yieldlab.net yieldlove.com yieldmo.com yieldoptimizer.com zedo.com zemanta.com zeotap.com zergnet.com
'''.split()
_NOT_THE_PAGE = ['sub_frame', 'stylesheet', 'script', 'image', 'font', 'object', 'xmlhttprequest', 'ping', 'media', 'websocket', 'other']


def clean(value):
    """The stored form: only the names above, only a clear yes."""
    return {kind: True for kind in KINDS if value.get(kind) is True} if isinstance(value, dict) else {}


def rules(saver):
    """The rules for the browser (declarativeNetRequest) for what this profile leaves out."""
    saver, out = clean(saver), []

    def leave_out(**condition):
        out.append({'id': len(out) + 1, 'priority': 1, 'action': {'type': 'block'}, 'condition': condition})
    if 'images' in saver:
        leave_out(resourceTypes=['image'])
    if 'video' in saver:
        leave_out(resourceTypes=['media'])
        leave_out(regexFilter=_VIDEO_FILE, isUrlFilterCaseSensitive=False, resourceTypes=['xmlhttprequest', 'other'])
        leave_out(requestDomains=_VIDEO_HOSTS, resourceTypes=['xmlhttprequest', 'media', 'other'])
    if 'ads' in saver:
        leave_out(requestDomains=sorted(set(_AD_HOSTS)), resourceTypes=_NOT_THE_PAGE)
    return out


def words(saver):
    """'pictures, video and advertising', or ''."""
    names = [{'images': 'pictures', 'video': 'video', 'ads': 'advertising'}[kind] for kind in KINDS if kind in clean(saver)]
    return ' and '.join([', '.join(names[:-1]), names[-1]] if len(names) > 1 else names)
