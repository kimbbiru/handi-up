"""Review only incoming YouTube lessons and an explicitly audited historical batch."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import unicodedata

import collect as c

AUDIT = {vid: group for group, ids in json.loads(
    Path(__file__).with_name("lesson-review-20261228.json").read_text("utf8")).items()
    for vid in ids}

FOLLOWUP = json.loads(Path(__file__).with_name("lesson-review-followup.json").read_text("utf8"))
AUDIT.update(dict.fromkeys(FOLLOWUP["extra"], "followup"))

REVIEW357 = json.loads(Path(__file__).with_name("lesson-review-357.json").read_text("utf8"))
AUDIT.update(dict.fromkeys(REVIEW357["extra"], "review357"))

REVIEW171 = json.loads(Path(__file__).with_name("lesson-review-171.json").read_text("utf8"))
AUDIT.update(dict.fromkeys(REVIEW171["extra"], "review171"))

REVIEW224 = json.loads(Path(__file__).with_name("lesson-review-224.json").read_text("utf8"))
AUDIT.update(dict.fromkeys(REVIEW224["extra"], "review224"))

REVIEW181 = json.loads(Path(__file__).with_name("lesson-review-181.json").read_text("utf8"))
AUDIT.update(dict.fromkeys(REVIEW181["extra"], "review181"))
REVIEW173 = json.loads(Path(__file__).with_name("lesson-review-173.json").read_text("utf8"))
AUDIT.update(dict.fromkeys(REVIEW173["extra"], "review173"))
REVIEW214 = json.loads(Path(__file__).with_name("lesson-review-214.json").read_text("utf8"))
AUDIT.update(dict.fromkeys(REVIEW214["extra"], "review214"))
REVIEW196 = json.loads(Path(__file__).with_name("lesson-review-196.json").read_text("utf8"))
AUDIT.update(dict.fromkeys(REVIEW196["extra"], "review196"))
REVIEW79 = json.loads(Path(__file__).with_name("lesson-review-79.json").read_text("utf8"))
AUDIT.update(dict.fromkeys(REVIEW79["extra"], "review79"))
VERIFIED_HOLDS = {vid: review["recoverReasons"].get(vid, "shot")
                  for review in (REVIEW173, REVIEW214, REVIEW196, REVIEW79) for vid in review["recover"]}
RECOVER = [vid for review in (FOLLOWUP, REVIEW357, REVIEW171, REVIEW224, REVIEW181)
           for vid in review["recover"]] + list(VERIFIED_HOLDS)

# Tags and channel names are discovery hints, not evidence of instruction.
TAG = re.compile(r"#[^\s#]+")
CHALLENGE = re.compile(r"챌린지|첼린지|챌린쥐|challenge|미션|성공할까|대결했|복수전|봉인해|맞출자신|예술구라인")
SHOW = re.compile(r"어쩌다잘맞은|죽빵선수|하이런|최고의샷|bestshot|퍼펙트샷|하이라이트|명장면|굿샷|나이스샷|대역전|매치포인트|게임중잘친샷|득점영상|"
                  r"연습게임|개인연습중|잘친듯|절묘한|환상적|현란한|아슬아슬|멋지게|"
                  r"만나고왔|완벽한두께조절|고수는이렇게빠짐|해결하는재미|대박샷|놀라게|구장\d+점|화낼거야|highlights?|trickshots?|vlog")
OTHER = re.compile(r"포켓팅|사이드포켓|바디턴기초|게임기록|실제게임영상|메뉴수정영상|당구게임|마스터즈.{0,10}업데이트")
HOW = re.compile(r"방법|치는법|보는법|잡는법|활용법|사용법|연습법|조절법|계산|공식|공략|기준점|원리|이유|가르쳐|키스제거|당점찾기|당점보정|"
                 r"해설|분석|교정|정리|비교|주의하|응용|겨냥하|해보세요|기억하세요|"
                 r"핵심|(?:당점|두께|회전)설정|간편|기준[+점]|만드는|만드려면|사용하세요|참조|중요|연장선|따라할|알려드|연습하세요|난구풀이|설명|기본기|"
                 r"howto|explained|tutorial|hướngdẫn|cáchđánh|解説|使い方|méthode")
PARAM = re.compile(r"\d+(?:시(?!즌|스템|합)(?:반)?|팁|두께|포인트|/\d+두께)|[상중하]단(?:당점|팁|효과)|"
                   r"\d+%두께|\d+칸기울|(?:출발|도착|당점)[+\-][가-힣\d]+=(?:출발|도착|당점|회전)|"
                   r"당점(?:down|up)|두께부터줄|정면두께|두께빼고|무조건얇게|키스가납|당점만반대로|(?:두께|당점|회전)(?:를|을|만)?(?:낮추|내리|줄이|바꾸|바꿔|빼보)|"
                   r"(?:얇은|두꺼운)두께(?:로|하나로|와)|(?:큐를|큐대)깊|시스템사용|밀어주는스트|두께조절이어려|어떻게칠|"
                   r"(?:두께|당점)(?:의)?(?:별|하나로|차이|변화|선택)|(?:절반|반두께|맥시멈)당점|\d+[-+]\d+=\d+")
LESSON = re.compile(r"레슨|강좌|강의|강습|초급|중급|입문|교본|법칙|기초|연습배치|연습방법|"
                    r"lessons?|practicestroke|lecci[oó]n|sistema|système|leçon|bàitập|kỹthuật|レッスン|練習")
SHOT = re.compile(r"돌리기|돌려치기|리버스|더블|뱅크|바운딩|[가-힣]+치기|횡단|종단|대회전|"
                  r"앞돌|뒤돌|옆돌|스트로?크|스트록|두께|당점|시스템|키스|배치|당구|쿠션|회전|샷")


# Separate teaching evidence from loose promotional keywords such as "응용".
EXPLAIN = re.compile(r"공략법|치는법|조준법|연습법|계산법|찾는법|분석|해설|교정|설명|원리|비교|tutorial|howto|hướngdẫn")
STUDY = re.compile(r"(?:당점|두께|회전|스트로크)(?:의)?(?:이해|효과|차이|조절법|조절요령|조합|찾는법)|"
                   r"당구공부.{0,18}(?:시스템|가지케이스)|배치배워|이미지볼.{0,6}큐선|"
                   r"당구오답노트|기울기(?:는|=)회전|충돌에너지.{0,6}키스빼기|"
                   r"(?:이용한|활용한)(?:두께|회전|당점)조절|정두께로?밀|낮은당점으로|업샷.{0,12}해주|같은배치.{0,5}다른스트로크|"
                   r"두께.{0,4}당점.{0,4}스트로크|두께인가.{0,2}회전인가|칠때의당점|"
                   r"^\d{1,4}\).{0,24}(?:수구|두가지샷|목적구|스트로크|이미지큐잉|당구의원인|배우면|샷을하면)")
RECORDING = re.compile(r"실전연습.{0,5}(?:\d{2,4}년\d{1,2}월|.{0,10}샷등)|유튜브보고따라했|"
                       r"엄살당구|구장\d+점.{0,15}님|당점의매력.{0,4}굿|(?:첫|두|세|네|다섯)번째샷")
BRIEF = re.compile(r"따라하기[초중상]+급\(.{1,20}\)|.{0,10}시스템응용샷|(?:두꺼운|얇은)두께(?:에키스제거|와스피드)\W*|"
                   r"(?:중?[상중하]단)?(?:\d시)?(?:\d팁)?(?:정회전|역회전|무회전)?(?:투뱅크|더블쿠션|키스대회전|되돌아오기|세워치기(?:응용)?)")
DIAGRAM = re.compile(r"기울기|입사각|반사각|분리각|연장선|[0-9]/[248]두께|시스템응용(?!샷)|두께연습|당점표시|조준점|회전량|이미지볼|(?:얇은|두꺼운)두께로|(?:편한|편안한)(?:두께|당점)")


# Numerical challenges, match titles and shot compilations also occur in long videos.
CONTEST = re.compile(r"(?:두께|뱅크|샷|쿠션|득점|연속|성공|치기|돌리기)(?:에도?)?도전|^도전.{0,12}(?:샷|두께|득점)|retaliation")
DISPLAY = re.compile(r"잘쳤습니다|기가막히|자신있게샷|당점은아름다움|극강의밀림|"
                     r"샷모음|뱅크모음|마지막득점|[0-9]+득점\W*$|이게어렵다|지렸다|"
                     r"과연결과는|각잡기참애매|감으로\W*$")
PAIR = re.compile(r"(?:앞돌리기|뒤돌리기|옆돌리기|빗겨치기|세워치기|걸어치기|리버스(?:엔드)?|더블|뱅크|되돌아오기)")
GUIDANCE = re.compile(r"(?:당점|회전)(?:을|를)?(?:너무|많이)?주지마|(?:장단장|단장단).{0,5}시스템|"
                      r"당점표시|두께가조절하기|(?:두께|당점).{0,5}정해진선택|많이사용하는두께|"
                      r"수평이기준|쿠션높이가기준|키스빼기위한|역회전.{0,5}찔러|얇게.{0,6}두껍게|"
                      r"(?:당점|두께).{0,6}(?:조준선|기준선)|(?:같은당점|당점과|기준당점).{0,12}(?:반사각|입사각)|입사각\d+도|aprendea|ejercicio|bộsố")


# Give specific coaching cues more weight than "lesson" in a tag or channel name.
COACHING = re.compile(
    r"체크포인트|(?:쳐|연습해|조절해)보세요|헷갈리.{0,5}분들|꼭알아야|(?:끌어|밀어)치면가능해|"
    r"당점보고칠|반두께.{0,12}초이스|(?:당점|두께).{0,5}먼저정하|위치합.{0,5}당점|"
    r"수구위치에따라|수구만.{0,8}판단|두께에따른|두께스트(?:로크|록)둘다신경|정확한두께를맞춰|숏과롱.{0,3}구별|"
    r"백스윙.{0,5}(?:작게|많이안)|큐를들어서키스|얇게치면키스.{0,4}빠져|키스.{0,5}(?:볼줄|[좌우]쪽으로제거)|"
    r"(?:그립|브릿?지|큐선).{0,20}(?:고쳐|습관|교정|연습)|밀어줘야|"
    r"(?:엄브렐러|플러스투).{0,10}(?:라인|코너)|시스템보정|fullplussystem|"
    r"바운딩기본배치|당점.{0,4}힘.{0,5}느낌|역회전.{0,4}빠른속도|두께.{0,2}당점.{0,2}스트로크")
# Only use a technical hashtag as the subject of an otherwise empty title.
TAG_SUBJECT = re.compile(r"#(?:\d{1,3}도당점|기울기는(?:회전|두께)|수직당점|정확한코너출발|회전량찾기|칸수가당점|비껴치기플러스(?:투|2))(?=#|$)")
SHOWCASE = re.compile(
    r"(?:당점|두께).{0,8}(?:완벽하네요|예술입니다|정확합니다)|멋지게해결|완벽히성공|"
    r"놀라게만든|당점의매력|실력검토|실력은[!?]|연습(?:log|브이로그)|"
    r"(?:예술구|묘기|트릭샷)도전|당구의신[-_]|4구당구마지막")
BARE_DEMO = re.compile(
    r"\W*난구풀이\W*(?:\d+|자주뜨는배치)?\W*|"
    r"(?:역?[상하]단당점(?:으로|을줬더니))\W*(?:applyingtopspin\W*)?|"
    r".{0,10}배치난구풀이\w{0,4}|.{0,8}짧게보내는기술\W*(?:thetechniqueofsendingitshort\W*)?|.{0,15}(?:짧게|길게)[상하]단효과\W*")


# Challenges may appear only in thumbnail lettering while the title gives
# an extreme cut fraction. Technique breakdowns still take precedence.
TRIES = re.compile(r"(?:열|\d+)번(?:쳐서|중|시도).{0,6}몇(?:번|개)|몇번(?:이나)?(?:가능|성공)|한판승부|실전.{0,10}제자.{0,6}대결")
REACTION = re.compile(r"멋진난구풀이|난구(?:풀이|문제).{0,6}완벽히해결|오늘(?:의)?득점|"
                      r"두께씨(?:가|는|를|때문)|두께로만돌려버리기")
INSTRUCTION = re.compile(
    r"두께.{0,5}맞추는요령|브릿?지길이조절|절반두께.{0,10}이동거리|"
    r"속도보다(?:는)?두께|당점과회전만알면|당점의?수정제안|당점.{0,3}두께만으로|당점무시두께로만각만들기|"
    r"포지션플레이.{0,4}연습|초이스.{0,8}빅볼|잡고뒤돌리기치는공|같은배치난구풀이|쿠션에붙어.{0,15}밀어쳐서|"
    r"(?:뱅크|걸어치기|돌리기).{0,6}이렇게(?:쉽게|쳐야)|장단장은이렇게|죽은공의특징|"
    r"(?:뱅크|시스템).{0,4}보정편|다운샷.{0,8}짧은각|"
    r"팔로[우오].{0,5}길게|역회전이끝까지|느리게미는분리|파이브[앤엔]하프로|칸수가당점")
# A collection of shot names with tip counts may be a scoreboard clip.
SHOT_LIST = re.compile(r"더블|뒤돌|앞돌|옆돌|아코디언|접시|파앤합|대회전|넣어|뱅크|단(?:[역정]회전)?\d팁")
PAIRED = re.compile(r"(?:slice[&+]speed|당점[&+]speed|두께[&+]당점)\d*")


# Some clips sell lessons or celebrate a first score. The word "입문"
# or "레슨" on its own is not proof that the clip teaches a technique.
PROMOTION = re.compile(r"레슨(?:프로그램|가격|비용|수강료)안내|(?:당구)?큐강추|구매문의.{0,12}문자먼저|"
                       r"(?:정규|개인|원포인트)레슨.{0,10}\d+만원")
OFF_TOPIC = re.compile(r"poollessons?(?:#|\d)|poolplayers\.com|(?:4구|사구)당구(?:기초)?연습")
THREE_RAIL = re.compile(r"(?:3|쓰리|세)[쿠큐]션")
SUCCESS_CLIP = re.compile(r"입문\d+(?:회|일)차.{0,22}성공|(?:첫|최초)득점성공|득점샷모음|"
                          r"스쳤는데득점|난구\d+선|(?:돌리기|치기)스페셜|puratécnica.{0,20}tienesqueverla")
DRILL = re.compile(
    r"3[쿠큐]션암산|두개의당점을활용|상중하당점의구분|"
    r"같은당점.{0,4}속도로|배치에따라.{0,8}회전량|회전이많아야|두께당점속도.{0,5}정했|"
    r"초구(?:배치)?(?:랑|와).{0,4}각이(?:같|비슷)|역회전반팁.{0,2}한팁|"
    r"구멍치기(?:는)?약하게|착각하는좁은구멍|(?:출발|시작)위치\+도착위치=당점|"
    r"회전량찾기|기울기0으로|정면에회전만.{0,5}주고|관통샷당점|밀림을억제|스핀볼은두께|"
    r"키스.{0,5}타격.{0,3}조절|타격은더.{0,2}당점|쿠션먼저.{0,10}풀기|"
    r"코너회전.{0,6}풀기|(?:당점|타점)오류\d+시|두꺼운두께로키스제거|"
    r"상단당점으로길어지|쿠션맞고끌어야|(?:너무)?강하게칠필요없|바운딩넘치지않게당점")
# The tiny instruction band on vertical thumbnails often contains both
# the clock position and the tip count, even when the title is only tags.
CLOCK_TIPS = re.compile(r"(?:1[0-2]|[1-9])시(?:[0-5]?\d분|반)?[.,·:/-]?\d(?:[.,]\d)?팁")
LABEL_ONLY = re.compile(r"\d{6,8}얇은두께로.{0,4}|정면두께의?원뱅크\W*|하단당점의활용\W*|"
                         r"두께와당점그리고힘조절\W*|얇은두께와비틀림없이.{0,10}|"
                         r"이스트로크를기억하세요\d*(?:\(rememberthisstroke\.?\))?|"
                         r"\W*난구풀이\W*까다로운배치를편안하게\W*|시스템응용(?:해서)?\W*")


# Keep broadcast labels and requests for advice separate from actual teaching.
REEL = re.compile(r"명장면|몰아보기|시즌베스트|하이라이트")
EVENT = re.compile(r"챔피언십|챔피언쉽|팀리그|월드컵|투어|(?:l?pba|umb|kbf).{0,12}(?:시즌|결승)")
REQUEST = re.compile(r"(?:아시는분.{0,8})?설명(?:을)?(?:좀)?(?:해주세|부탁|가능|해주실)")
PLAY_CLIP = re.compile(
    r"방법을알아도못치는공|핸디.{0,4}올려야|명품샷|급발진샷|#뽀록당구|"
    r"이렇게들어가면|감으로치면|번엔성공하길|샷.{0,65}레슨장인|(?:[0-9]+점|동호인).{0,8}난구해결하기|"
    r"두께와스트(?:록|로크).{0,12}샷들")
SERIES_SHOT = re.compile(r"돌리기|뒤돌|앞돌|옆돌|걸치기|걸어치기|비[껴겨]|구멍|횡단|세워|"
                         r"더블|접시|바운딩|뱅|시스템|파앤하프|스네이크샷")
# Short clips often use identical English training titles on every shot.
# Compare the entire non-tag title. Keep concrete drills, not bare labels.
TRAINING_LABEL = re.compile(
    r"(?:(?:moreenglish|reversespin)\W*)?(?:billiards?(?:trick)?)?tipsandtechniques?|"
    r"(?:(?:3cushion)?billiards?|3cushion|best|billiards?\W*fabulous)?training(?:time|shot)?\W*|"
    r"homeshot/?billi?ards?\W*|\W*howtotrainbilliards?\W*")
PRACTICE_LABEL = re.compile(
    r"(?:입사)?반사계산해서하프시스템|시스템응용\d뱅크|(?:정밀하게)?계산해서굿샷|"
    r"\W*난구풀이\W*(?:제가)?좋아하는배치.{0,6}|.{0,12}(?:두께|회전|당점)설정이중요했(?:음|다)\W*")
# A creator may post unrelated outings, matches or product instructions.
# Neither the channel name nor a word like "초보" or "sistema" proves a lesson.
OUTING = re.compile(r"등산(?:초보|브이로그|일기|코스)|산행(?:브이로그|일기)")
WRAP = re.compile(r"(?:감는|접착식|부착식)(?:당구)?큐?그립(?:사용|부착|설치)|큐그립(?:감는법|교체법)")
VICTORY = re.compile(r"\d+점(?:경기|시합)(?:에서)?(?:의)?승리|(?:경기|시합)에서거둔승리")
CLUB_SCORE = re.compile(r"\[\d+점\].{0,60}(?:연속\d*득점|공략(?:으로)?성공)")
COMIC_SHOT = re.compile(r"어쩌다이렇게(?:됐|되었)지|미안해친구|whathappened\W*sorry\W*friend")
# Require a relationship, instruction or placement, not a shot name by itself.
TECHNIQUE = re.compile(
    r"회전(?:은|을)?(?:적게|줄이고)[,·~]*(?:두께(?:는|를)?)?(?:두툼|두껍)하게|"
    r"(?:샷|스트로크)을?짧게(?:하는배치|치는게|치는것이)|"
    r"(?:1|제1)적구위치(?:이동|변화)?별.{0,6}스트(?:록|로크)연습|"
    r"두께를?(?:먼저)?(?:정하|설정해).{0,12}(?:당점|나머지)|짧은스트(?:로크|록).{0,22}정확도|"
    r"(?:1|2|3|4)쿠션위(?:치)?.{0,4}정하고|무회전입사반사|(?:단단장|장단장)더블쿠션으로|"
    r"제1적구.{0,4}(?:단단장|장단장)|장단[으오]로걸려야|장축타[겟깃켓]팅|회전량으로.{0,2}장축타격|"
    r"무회전.{0,10}(?:장더[블물]|두께에집중)|"
    r"두께.{0,3}당점.{0,3}큐각도|(?:키스|쫑)(?:를)?(?:내고치는배치|빼는두께)|"
    r"회전이.{0,5}있어야하는배치|\d+분의\d+시스템|\d+/\d+시스템.{0,6}알아야|"
    r"두께가.{0,5}확률을높|휘지않게(?:두|투|[12])팁|"
    r"(?:비율의?기울기|4쿠션(?:위치|으로가는길)).{0,15}(?:뱅크|적구)|뱅크.{0,12}(?:비율의?기울기|4쿠션위치)|"
    r"(?:백스윙|팔로[우오]|큐의길이).{0,14}배치(?:마|에따라)|배치를.{0,6}뱅크샷으로버리지|"
    r"(?:초이스|선택).{0,20}편안한두께|당점(?:을)?알려(?:드|줬)|회전.{0,4}두께감각익히|"
    r"(?:앞|옆|뒤)돌리기.{0,6}감각만잡으|걸어치기두께고민|보정.{0,6}쿠션날|"
    r"\d+(?:°|도)를?활용한.{0,6}뱅크|뱅크구멍넣기.{0,4}(?:쉬워|방법)|"
    r"시스템이란|놓치면안되는.{0,5}공배치")


def compact(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value).casefold())


def reason(row, words=""):
    """A concrete explanation can override a sensational title or a game still."""
    full = unicodedata.normalize("NFKC", row["title"])
    # '하이원리조트' is a sponsor, not a reference to '원리' (principles).
    title = compact(TAG.sub(" ", full)).replace("하이원리조트", "")
    thumb = compact(words).replace("하이원리조트", "")
    signals = compact(full) + "|" + thumb
    if OUTING.search(title) and not re.search(r"당구|쿠션|스트로크|당점", title):
        return "other"
    if WRAP.search(title) and not THREE_RAIL.search(title):
        return "promotion"
    if PROMOTION.search(title) or PROMOTION.search(thumb):
        return "promotion"
    if (re.search(r"\bpool\s+lessons?\b", full, re.I) or "poolplayers.com" in thumb
            or (not THREE_RAIL.search(title + "|" + thumb)
                and (OFF_TOPIC.search(title) or OFF_TOPIC.search(thumb) or re.search(r"동서남북.{0,12}공모으기|공모으기.{0,6}동서남북|붙은1적구모으기", title)))):
        return "other"
    if (not THREE_RAIL.search(signals)
            and (re.search(r"(?:밀어치기|끌어치기)공모으기", title)
                 or (re.search(r"4구|사구", row.get("channel") or "")
                     and re.search(r"2쿠션공략|(?:저점자|초보).{0,12}백날연습|\d+에서.{0,8}400으로", title+"|"+thumb)))):
        return "other"
    if OTHER.search(title):
        return "other"
    short = row.get("format") == "short" or 0 < (row.get("seconds") or 0) <= 90
    training = short and TRAINING_LABEL.fullmatch(title)
    # Only instructional context can override a challenge, not a hashtag or "응용".
    if (not training and EXPLAIN.search(REQUEST.sub("", title))) or EXPLAIN.search(REQUEST.sub("", thumb)):
        return ""
    if VICTORY.search(title) or ("⚔" in title and re.search(r"3bandas|tresbandas|duelo", title)):
        return "match"
    if (REEL.search(title) and EVENT.search(signals)) or REQUEST.search(title):
        return "highlight"
    if ("🆚" in row["title"] or re.search(r"\s+vs\.?\s+", full, re.I)
            or re.search(r"[가-힣]{2,}\s*:\s*[가-힣]{2,}\s*프로\s*\(\s*l?pba\s*랭킹", full, re.I)):
        return "match"
    if TRIES.search(signals) or (0 < (row.get("seconds") or 0) <= 20
                                 and re.search(r"100분의(?:99|1)두께", title)
                                 and not (HOW.search(title) or DIAGRAM.search(thumb))):
        return "challenge"
    if CHALLENGE.search(signals) or CONTEST.search(signals):
        return "challenge"
    if short and PLAY_CLIP.search(signals):
        return "highlight"
    if SUCCESS_CLIP.search(title) or SUCCESS_CLIP.search(thumb):
        return "highlight"
    if re.search(r"레슨문의|불꽃슛|전국대회\d+부|이게들어가네|난구먹방", title):
        return "highlight"
    if (re.search(r"하단당점", title) and CLOCK_TIPS.search(thumb)
            and (row.get("seconds") or 0) > 30):
        return ""
    if SHOWCASE.search(title) or SHOWCASE.search(thumb):
        return "highlight"
    if REACTION.search(title) or REACTION.search(thumb):
        return "highlight"
    if not THREE_RAIL.search(signals) and re.search(r"4구|사구", row.get("channel") or ""):
        if re.search(r"세리연습|실력.{0,5}늘.{0,6}착각|4구당구의", title+"|"+thumb):
            return "other"
    # Let the second OCR pass and a genuine diagram rescue vague titles.
    if ((short and (CLUB_SCORE.search(title) or COMIC_SHOT.search(title)))
            or ("동네당구" in title and re.search(r"(?:당점|스트로크|스트록)이?어려워요", title))):
        if not (row.get("cueDiagram") or HOW.search(thumb) or PARAM.search(thumb)
                or DIAGRAM.search(thumb) or TECHNIQUE.search(thumb) or TECHNIQUE.search(title)):
            return "shot"
    if row.get("cueDiagram") and re.search(r"배치|세우기|장쿠션|단쿠션", title):
        return ""
    if training:
        if (row.get("cueDiagram") or PARAM.search(thumb) or DIAGRAM.search(thumb)
                or HOW.search(thumb.replace(title, "")) or TECHNIQUE.search(thumb)):
            return ""
        return "shot"
    if (short and PRACTICE_LABEL.fullmatch(title) and not row.get("cueDiagram")
            and not (PARAM.search(thumb) or DIAGRAM.search(thumb) or TECHNIQUE.search(thumb)
                     or HOW.search(thumb.replace("응용", "")))):
        return "shot"
    if "두께" in title and re.search(r"반팁|상단뿐|진행방향.{0,3}팁", thumb):
        return ""
    if not short and not (row.get("cueDiagram") or HOW.search(thumb) or PARAM.search(thumb)):
        if (re.fullmatch(r"(?:첫|두|세)번째배치난구(?:입니다)?\W*", title)
                or re.search(r"잘들어간날\W*$", title)):
            return "shot"
        if (not THREE_RAIL.search(signals) and re.search(r"4구|사구", row.get("channel") or "")
                and re.search(r"공모으기|조단\(리버스\)", title)):
            return "other"
    # A tiny two-colour caption may lose digits during OCR. Require both
    # an instructional context and shot-specific evidence. Never infer a tip value.
    if (row.get("instructionStrip") and re.search(r"난구풀이|당점오류|설계샷", signals)
            and re.search(r"리버스|당점|쿠션|코너|밀집난구|배치|단-단-장", thumb)):
        return ""
    if (TECHNIQUE.search(title) or TECHNIQUE.search(thumb)
            or re.search(r"무회전코너각|키스(?:를)?보고치는배치", signals)):
        return ""
    if row.get("contactIllustration") and re.search(r"부드럽게|강하게|세기|조절|회전|당점", title):
        return ""
    if DRILL.search(title) or DRILL.search(thumb):
        return ""
    if CLOCK_TIPS.search(thumb) and re.search(r"공략|활용|배치|쿠션|당점|넣어치기", thumb):
        return ""
    if INSTRUCTION.search(title.replace("두깨", "두께")) or INSTRUCTION.search(thumb):
        return ""
    if COACHING.search(title) or COACHING.search(thumb):
        return ""
    if (row.get("thumbnailReviewed") and not re.search(r"\w", title)
            and (row.get("seconds") or 0) >= 30 and TAG_SUBJECT.search(compact(full))):
        return ""
    if GUIDANCE.search(title) or GUIDANCE.search(thumb):
        return ""
    if DISPLAY.search(title) or DISPLAY.search(thumb):
        return "highlight"
    if row.get("strikePanel") and re.search(r"당점|두께|스피드|speed|slice|position|회전", signals):
        return ""
    if row.get("thumbnailReviewed") and PAIRED.fullmatch(title):
        return ""
    if (0 < (row.get("seconds") or 0) <= 60 and LABEL_ONLY.fullmatch(title)
            and not row.get("cueDiagram")
            and not (thumb not in title and (DIAGRAM.search(thumb) or PARAM.search(thumb) or HOW.search(thumb)))):
        return "shot"
    if row.get("cueDiagram") and re.search(r"당점|회전|두께|뱅크|걸어치기", signals):
        return ""
    if DIAGRAM.search(thumb) or STUDY.search(thumb):
        return ""
    if RECORDING.search(title) or RECORDING.search(thumb):
        return "highlight"
    # In a brief game clip a label repeated in the thumbnail adds no evidence.
    if 0 < (row.get("seconds") or 0) <= 30 and (
            BRIEF.fullmatch(title) or BARE_DEMO.fullmatch(title) or ("#실전당구" in signals and len(title) <= 16
            and re.search(r"^\w{0,2}단(?:역회전)?\d팁", title))):
        if not (PARAM.search(thumb) and thumb not in title and title not in thumb):
            return "shot"
    if short and re.search(r"#대대\d+점", signals) and re.search(r"오늘.{0,8}위주로", title):
        return "shot"
    # Shot compilations can include useful-looking numbers or "응용" in
    # each label. Keep technique breakdowns and illustrated lessons.
    if (short and "_" in title and sum(bool(SERIES_SHOT.search(s)) for s in title.split("_")) >= 2
            and not (row.get("cueDiagram") or HOW.search(title.replace("응용",""))
                     or HOW.search(thumb) or PARAM.search(thumb))):
        return "shot"
    # A single numeric label in a player's practice log is not enough.
    if (0 < (row.get("seconds") or 0) <= 30
            and re.search(r"#(?:당린이|당구스트(?:로크|록)연습|\d+점)", signals)
            and re.fullmatch(r'\W*(?:\d{1,3}%두께로(?:강하게|약하게)|당점\d+시(?:\d+분|반)?\d팁)\W*', title)
            and not (row.get("cueDiagram") or PARAM.search(thumb) or HOW.search(thumb))):
        return "shot"
    if HOW.search(title) or HOW.search(thumb):
        return ""
    if (short and re.search(r"\d팁", title) and ("_" in title or "과" in title)
            and len(SHOT_LIST.findall(title)) >= 2 and not (PARAM.search(thumb) and thumb not in title and title not in thumb)):
        return "shot"
    if PARAM.search(title) or PARAM.search(thumb):
        return ""
    if "레슨" in thumb and "레슨" in title:
        return ""
    if SHOW.search(signals):
        return "highlight"
    if short and re.search(r"^.{0,12}cú.{0,16}kỹthuật\W*$", title):
        return "shot"
    if STUDY.search(title) or LESSON.search(title) or LESSON.search(thumb):
        return ""
    # Shot-only titles previously bypassed the check if uploaded as long form.
    if (not short and "실전연습" in title and re.search(r"초구를?#(?:엇각)?(?:뒤돌|앞돌|옆돌)", signals)
            and not (row.get("cueDiagram") or row.get("strikePanel") or row.get("contactIllustration"))):
        return "shot"
    if not short and len(title) <= 30 and not re.search(r"시스템|연습|보정|기준|패턴|배우|꿀팁", title):
        if (len(PAIR.findall(title)) >= 2 and re.search(r"와|과|그리고|,|종세트", title)
                or re.fullmatch(r"(?:원|투|쓰리|[123])뱅크의정석\W*", title)):
            return "shot"
    # A title consisting only of hashtags or a shot label is common on clips.
    if not re.search(r"\w", title):
        return "tags"
    if short and re.search(r"각도알면|힘빼고|분리각|기술|비밀|고른다|범인은|몇번당점|연습편|"
                           r"중상단|키스가위험|두께와당점|시스템은|당점과두께|두께.?당점[?]", title):
        return ""
    if short and (SHOT.search(title) or title.endswith("system") or "#공략길" in signals or row.get("shots")
                  or row.get("evidence") == "specialist+technical-title"):
        return "shot"
    return ""


class Screen:
    def __init__(self, saved, blocked, now, limit=450):
        self.held = saved.setdefault("heldLessonRecords", {})
        quality = saved.setdefault("lessonQuality", {})
        self.reasons = quality.setdefault("reasons", {})
        self.pending = quality.setdefault("pending", {})
        self.counts = quality["last"] = Counter()
        self.protected = (set(saved.get("rejected", [])) | set(saved.get("teamLeagueClips", {}))
                          | set(saved.get("publicSourceReviews", {})))
        self.blocked = blocked
        self.blocked.update(AUDIT)
        self.blocked.update(self.held)
        self.stamp = now.isoformat(timespec="seconds")
        self.limit = limit

    def hold(self, row, why):
        vid = row["id"]
        self.held.setdefault(vid, row)
        self.reasons.setdefault(vid, [self.stamp, why])
        self.blocked.add(vid)
        self.counts[why] += 1

    def reconcile(self, existing, known):
        # Only exact reviewed IDs may change old catalogue rows.
        kept = []
        for row in existing:
            vid = row["id"]
            if vid in AUDIT:
                self.hold(row, "audit/" + AUDIT[vid])
                known.discard(vid)
            else:
                kept.append(row)
        removed = len(existing) - len(kept)
        existing[:] = kept
        # Reverse only our own automated holds. Preserve older or independent exclusions.
        for vid in RECOVER:
            if vid in known or vid not in self.held or vid in AUDIT:
                continue
            previous = self.reasons.get(vid, [None, None])[1]
            # Match this audit to the original hold reason, including a
            # misclassified highlight. Never undo a separate manual hold.
            if vid in VERIFIED_HOLDS:
                if previous != VERIFIED_HOLDS[vid]:
                    continue
            elif previous not in ("shot", "tags"):
                continue
            if vid in self.protected:
                continue
            existing.append(self.held.pop(vid))
            self.reasons[vid] = [self.stamp, "restored"]
            known.add(vid)
            self.blocked.discard(vid)
            self.counts["restored"] += 1
        for vid in list(self.pending):
            if vid in known or vid in self.blocked:
                del self.pending[vid]
        # Rotate transient failures so one inaccessible thumbnail cannot stall others.
        retry = {vid: self.pending.pop(vid) for vid in list(self.pending)[:min(100, self.limit)]}
        self.filter(retry)
        self.blocked.update(self.pending)
        existing.extend(retry.values())
        known.update(retry)
        self.counts["retriedAccepted"] = len(retry)
        return removed

    def read(self, row):
        from history_thumbnails import inspect
        row["thumbnailUrl"] = "https://i.ytimg.com/vi/" + row["id"] + "/hqdefault.jpg"
        row["thumbnailAttempt"] = self.stamp
        letters = []
        if inspect(row, letters.append, lambda words: reason(row, words) in ("shot", "tags")):
            return "".join(letters)
        return None

    def filter(self, additions):
        # Run before publisher enrollment and source counts, including Atom and seed fallback.
        candidates = []
        for vid, row in list(additions.items()):
            if vid in self.blocked or not c.ID.fullmatch(vid):
                del additions[vid]
            else:
                candidates.append(row)
        candidates.sort(key=lambda row: not reason(row))
        if not candidates:
            return
        todo = candidates[:self.limit]
        self.limit -= len(todo)
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(self.read, todo))
        for i, row in enumerate(candidates):
            vid = row["id"]
            words = results[i] if i < len(results) else None
            if words is not None:
                self.counts["checked"] += 1
            why = reason(row, words or "")
            if words is None:
                # Even promising titles can hide a challenge in the thumbnail.
                self.pending[vid] = row
                self.blocked.add(vid)
                self.counts["deferred"] += 1
            elif why:
                self.hold(row, why)
            else:
                continue
            del additions[vid]
