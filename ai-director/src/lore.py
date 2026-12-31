"""What every NPC knows about itself, the others and the realm, and its small talk (`personas/lore.yaml`).

The same facts serve twice: as grounding in the language model's prompt, and as the spoken answer without one."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

import yaml

from .worker_chat import _clean, is_question, mentions, strip_tags

_YOU_VI = r"(?:ban|co|chi|anh|ong|ngai|bac|cu|thay|nguoi|may|than|ngươi|ba|chu|em)"
# Topics about the NPC itself and small talk, first match wins. Read on text without accents and punctuation.
_ABOUT_ME: tuple[tuple[str, re.Pattern[str]], ...] = tuple((k, re.compile(p)) for k, p in (
    ("greet", r"^(?:hi|hello|hey|good (?:morning|evening|afternoon)|morning|evening)(?: there)?(?: \w+)? (?:nice|lovely|good|beautiful) (?:morning|day|evening|night|weather)\b"),
    ("how", r"\bhow (?:exactly )?(?:do|does|is) (?:\w+ ){1,4}work\b|\bhow exactly\b|\btell me more\b|\bin (?:more )?detail\b|\bexplain\b|\bmore about (?:you|your|yourself)\b"
            r"|\b(?:hoat dong|van hanh) (?:\w+ )?(?:sao|the nao|nhu the nao|ra sao)\b|\bchi tiet\b|\bnoi (?:ro|them)\b|\bcu the\b"),
    ("passage", r"\b(?:let me (?:pass|go|through)|(?:don t|dont|do not|no) (?:want (?:to|any) )?(?:fight|trouble)|in peace|spare me|toll|tribute|immunity|leave me alone|pay you|what do you want|how (?:do|can) i (?:pass|get (?:past|through|by))|have no (?:iron|gold|money|coins?)|how about \d+ (?:iron|gold)|(?:i m|i am) broke|passing (?:by|through)|out of my way|^(?:\d+ )?(?:iron|gold)(?: ingots?)?$|pay (?:you )?later)\b"
                r"|\b(?:khong (?:muon )?danh|cho (?:toi |ta |minh )?qua|de (?:toi|ta) di|tha cho|tranh duong|dinh chien|lo phi)\b"
                rf"|\b{_YOU_VI} muon gi\b|\bkhong co (?:sat|vang|tien)\b|\b(?:sao|the nao) (?:\w+ )?di qua\b"),
    ("struck", r"\bif (?:you die|you (?:get|are) (?:killed|slain|hurt)|i (?:hit|kill|beat|strike|attack|slay) you)\b|\bwhen you die\b|\bwhat do you drop\b|\byou drop\b"
               r"|\b(?:reward|get) (?:for|if) (?:winning|beating you|i (?:win|beat you))\b"
               rf"|\b{_YOU_VI} nga xuong\b|\bdanh (?:thang|bai) {_YOU_VI}\b|\bgiet (?:duoc )?{_YOU_VI}\b|\b{_YOU_VI} (?:ma )?(?:chet|gap quai|bi giet)\b"),
    ("wares", r"\b(?:ban|co) (?:nhung |cai )?(?:gi|mon gi|do gi)(?: ban)?(?: (?:vay|the|khong|day))?$|\bwhat (?:do|are) you (?:sell|selling|have|trade)\b|\bwares\b|\bfor sale\b"),
    ("job", r"\bwhy (?:do|are|did) you (?:attack|block|rob|stop|hunt|follow|hate)\w*\b|\bsao (?:\w+ )?(?:chan duong|danh|tan cong|cuop)\b|"
            r"\bwho (?:are|r) (?:you|u)\b|\bwhat (?:are|r) (?:you|u)$|\byour name\b|\bare you the (?:strongest|best|boss|leader)\b|\babout yourself\b|\bintroduce yourself\b|\bwhat (?:do|can|could) you (?:do|build|offer)\b"
            r"|\bhow (?:do|can|should) i use you\b|\bhow can you help\b|\bhow (?:does|do) (?:it|this|that|you) work\b|\bwhat (?:is|s) your (?:job|work|trade)\b"
            rf"|\b{_YOU_VI} (?:la|ten) (?:ai|gi)\b|\bla ai (?:the|vay|day)\b|\b{_YOU_VI} la (?:boss|phu thuy|tho|linh)\b|\bten (?:la )?gi$"
            rf"|\b{_YOU_VI} (?:(?:co the|biet|dang|xay|nau|giup) )*(?:lam|giup|xay|nau|ban) (?:duoc |cho toi |cai )*(?:(?:nhung )?(?:gi|viec gi)|nghe gi)\b"
            r"|\bgiup (?:duoc )?gi\b|\blam (?:duoc )?(?:nhung )?gi(?: (?:vay|the|cho toi))?$|\blam nghe gi\b|\bgioi thieu\b|\bdung (?:\w+ )?(?:the nao|nhu the nao|lam sao)\b"),
    ("past", r"\byour (?:past|story|childhood)\b|\bhow did you (?:become|get here|end up|start)\b|\bwhere (?:are|do) you (?:from|come from)\b|\bbefore this\b|\bwhere (?:did you (?:learn|grow)|do you live|is your home)\b|\bsinh ra o\b"
             r"|\bhow long have you\b|\bwhy did you become\b|\bwho (?:made|created|trained|taught|raised) you\b|\bhow old are you\b|\bhave you (?:ever|seen|been)\b|\bwhat happened to you\b"
             rf"|\bqua khu\b|\btu dau (?:toi|den)\b|\blau chua\b|\bbao nhieu tuoi\b|\bsong bao lau\b|\bxay ra voi {_YOU_VI}\b|\btung (?:\w+ )+chua\b|\b{_YOU_VI} que o\b"),
    ("family", r"\b(?:married|wife|husband|girlfriend|boyfriend|(?:any|your) (?:friends?|family|kids|children|brothers?|sisters?))\b|\b(?:nguoi yeu|vo con|co vo|co chong|gia dinh|ban be)\b"),
    ("comfort", r"\bi (?:am|m|feel) (?:so |very |really )?(?:sad|bored|lonely|tired|down|scared)\b|\bmy (?:dog|cat|horse|wolf|pet|friend) (?:just )?died\b|\bmet qua$|^met (?:qua|ghe)\b|\b(?:toi|minh|tui|em|ta) (?:dang )?(?:buon|chan|met|so|co don)\b|\bchan (?:qua|ghe|the)\b|\bbuon qua\b"),
    ("joke", r"\bjokes?\b|\bfunny\b|\bmake me laugh\b|\btell (?:me )?a story\b|\bchuyen (?:cuoi|vui|hai)\b|\bke chuyen\b"),
    ("thanks", r"\bthanks?\b|\bthank (?:you|u)\b|^(?:ty|thx|tks|tysm)\b|\bcam on\b|\bcam ta\b"),
    ("feeling", r"\bhow (?:are|r) (?:you|u)\b|\bhow (?:was|is|s) (?:your|the) (?:day|night)\b|\bhow (?:is|s) (?:business|life|it going)\b|\bare you (?:ok|okay|happy|sad|tired|lonely|bored|angry|well)\b|\bdo you (?:ever )?(?:sleep|rest|get tired)\b"
                rf"|\b{_YOU_VI} (?:\w+ ){{0,2}}(?:thay the nao|co (?:khoe|met|vui|buon|co don|chan)|khoe khong|on khong)\b|\bkhoe khong\b|\bmet (?:khong|chua)\b|\bbuon ngu\b"),
    ("food", r"\b(?:hungry|eat|food|drink|beer|ale|dinner|breakfast|lunch|cook)\b|\b(?:doi|an (?:gi|com|chua|banh|khong)|uong|bia|ruou|nau mon)\b"),
    ("weather", r"\b(?:weather|rain|raining|rainy|sunny|snow|snowing|storm|cold today|hot today)\b|\btroi (?:\w+ )*(?:mua|nang|dep|nong|lanh|toi)\b|\bmua (?:roi|to|qua|hoai)\b|\bthoi tiet\b|\btroi (?:\w+ )*(?:the nao|ra sao|sao)\b|\b(?:nong|lanh) (?:qua|ghe|nhi|the)\b|\b(?:moon|starry|sunset|sunrise|trang (?:\w+ )*(?:dep|sang|tron))\b"),
    ("insult", r"\b(?:stupid|useless|idiot|ugly|dumb|trash|noob|loser|coward|hate you|worthless|you suck|you smell|crazy|madman|thief|liar)\b|\b(?:ngu|do ngu|do dien|khung|vo dung|luoi|xau (?:qua|the|vai|hoac)|do te|dang ghet|hen nhat)\b"),
    ("praise", r"\b(?:amazing|awesome|beautiful|handsome|good job|well done|great work|great job|nice (?!to|if|morning|day|evening|weather)\w+|respect you|impressive|i like you|love you|you are (?:great|cool|strong|the best))\b"
               r"|\b(?:gioi (?:qua|that|the|ghe)|hay lam|gon qua|thom qua|dep (?:qua|the)|xinh|dep trai|dep gai|tuyet voi|lam tot lam|lam tot qua|qua gioi|ngau qua)\b|\b(?:nhanh|gioi|kheo|dep|hay) (?:qua|ghe|that|vay)\b|\byou (?:are|re) (?:so |really |very )?(?:cute|pretty|nice|kind|funny|smart|brave)\b"),
    ("opinion", rf"\b(?:do you (?:like|love|enjoy|fear|prefer)|are you afraid|your favou?rite|what do you (?:like|think|love|fear))\b|\b{_YOU_VI} (?:co )?(?:thich|so|giau)\b"),
    ("bye", r"\b(?:bye|goodbye|farewell|see (?:you|ya|u)|good night|gotta go|go away|get lost)\b|\btam biet\b|\bhen gap lai\b|\bdi day\b|\bngu ngon\b"),
    ("greet", r"^(?:(?:oh|hey|well) )?(?:hi|hello|hey|yo|hail|ahoy|greetings|howdy|sup|good (?:morning|evening|day|afternoon)|well met)\b|^(?:xin |kinh )?chao\b|^(?:alo|e)\b$|^(?:good )?morning\b"),
    # Nothing that wants an answer, or a yes to no question at all: he hears it and waits
    ("ack", r"^(?:(?:ok(?:ay)?|oke|okie|yes|yeah|yep|no|nope|nah|sure|right|alright|all right|fine|cool|good|great|nice|wow|oh|ah|hm+|haha\w*|hehe\w*|hihi\w*|lol|lmao|kk|i see|got it|(?:maybe |not )?(?:later|today|now)|maybe|perhaps|lat nua|de sau|"
            r"never ?mind|forget it|be careful|take care|careful|u|uh|um|vang|da|khong|thoi|khoi|duoc|dong y|the a|vay a|a|o|the|vay|roi|hay|tot|hieu roi|biet roi|can than|cu the|luon|di|nhe|nha|then|it)(?: |$))+$"),
))
# "the villagers are so dumb", "the roof is ugly": not said about him
_OF_OTHERS = re.compile(r"^(?:(?:the|my|his|her|their|our|those|these|that|this|all) )?(?!you\b)\w+ (?:is|are|was|were|looks?) (?!you\b)")
_TELLS = re.compile(r"\b(?:tell (?:me|us)|explain|describe|teach me|show me how|ke (?:ve|cho)|noi (?:ve|cho|ro|them)|giai thich|chi (?:toi|minh|em|ta) cach|huong dan)\b")
# "what are your moves?", "how do I beat you?", "điểm yếu của ông là gì": how his strong moves are survived
_ASKS_MOVES = re.compile(
    r"\bhow (?:do|can|could|would|should|to|did)\b.*\b(?:beat|fight|defeat|dodge|survive|kill|counter|avoid|handle|win against|stop)\b"
    r"|\b(?:moves?|weakness(?:es)?|weak (?:point|spot)s?|tricks?|attacks?|fighting style|special)\b|\bhow strong\b|\bdangerous\b"
    r"|\b(?:chieu(?: thuc)?|tuyet chieu|diem yeu|khac che|ne (?:the nao|sao|kieu gi))\b|\bdanh (?:\w+ ){0,3}(?:the nao|kieu gi|ra sao|sao)\b|\b(?:thang|ha) (?:\w+ ){1,3}(?:the nao|kieu gi|bang cach nao|sao)\b"
)

# Without its accents these are other words: "đói" (hungry) is not "đôi", "ngủ" (sleep) is not "ngu".
_REAL_WORD = {"insult": ("ngủ", "ngũ", "ngự", "xấu hổ"), "comfort": ("chân", "chặn", "bạn"), "food": ("đôi", "đối", "đợi", "đội", "mua ăn")}


class Lore:
    def __init__(self, data: dict[str, Any], cfgs: dict[str, dict[str, Any]], facts: dict[str, Any], also: Any) -> None:
        here = {"god_aetherion", *cfgs, *also}
        self.npcs: dict[str, dict[str, str]] = {n: me for n, me in data["npcs"].items() if n in here}
        for n, cfg in cfgs.items():
            if n not in self.npcs:  # one the owner added; a `lore` of its own in the same entry says it better
                self.npcs[n] = {
                    "voice": "rogue" if "tier" in cfg and cfg.get("is_bandit", True) else "warm", "does": f"is known as {cfg['title']}",
                    "job": f"I am {cfg['display_name']}, {cfg['title']}.", "past": "That is a long story, and not one for today.",
                    **(cfg.get("lore") or {}),
                }
        named = {str(c.get("mc_name", "")) for c in cfgs.values()}
        gone = [n.capitalize() for n in data["npcs"] if n not in here and n.capitalize() not in named]
        self._gone = re.compile(rf"\b(?:{'|'.join(gone)})\b") if gone else None
        self.realm: dict[str, dict[str, Any]] = data["realm"]
        self.voices: dict[str, dict[str, list[str]]] = data["voices"]
        self._passage: dict[str, str] = data["passage"]
        self._struck: dict[str, str] = data["struck"]
        self.remarks: dict[str, dict[str, list[str]]] = data["remarks"]
        self._cfgs = cfgs
        self._facts = facts

    @classmethod
    def load(cls, path: Path, cfgs: dict[str, dict[str, Any]], facts: dict[str, Any], also: Any = ()) -> Lore:
        """`also`: ids of NPCs that are there and have no entry in `cfgs`."""
        return cls(yaml.safe_load(path.read_text(encoding="utf-8")), cfgs, facts, also)

    def _say(self, text: str, **more: Any) -> str:
        if self._gone:  # nobody is sent to somebody who is not there
            text = " ".join(s for s in re.split(r"(?<=[.!?]) ", text) if not self._gone.search(s))
        return text.format_map({**self._facts, **more})

    def struck(self, npc_id: str) -> str:
        """What happens when this NPC is beaten."""
        own, cfg = self.npcs[npc_id].get("struck"), self._cfgs.get(npc_id, {})
        if own:
            return own
        if npc_id == "bram" or not cfg:
            kind = "worker"
        elif "Companion" in str(cfg.get("title", "")):
            kind = "fighter"
        elif "trades" in cfg:
            kind = "merchant"
        else:
            kind = "outlaw" if cfg.get("is_bandit", True) else "friend"
        gear = [str(g["item"]).split(":")[-1].split("[")[0].replace("_", " ") for g in cfg.get("gear_drops") or []]
        return self._say(self._struck[kind], gear=", ".join(gear[:4]) or "what I wear", bounty=3 * int(cfg.get("tier") or 1))

    def rule(self, npc_id: str, message: str, **live: Any) -> str:
        """The fact this question is about, in the NPC's own words where it has some; "" when it is about no rule."""
        text = strip_tags(message)
        me = self.npcs.get(npc_id)
        if me is None:
            return ""
        asks = is_question_like(text) or bool(_TELLS.search(_clean(text)))
        for topic, words in _OWN_TOPICS.items():
            if topic in me and (topic in _TOLD_ANYWAY or asks) and mentions(text, *words):
                return self._say(me[topic], **live)
        # Trial chambers are a place in the world, no Ascension Trial
        told = re.sub(r"(?i)\btrial chambers?\b|\bphòng thử thách\b", " ", text)
        for topic, entry in self.realm.items():
            if mentions(told, *entry["triggers"]):
                return self._say(me.get(topic) or entry["fact"], **live)
        return ""

    def talk(self, npc_id: str, player: str, message: str, pick: Callable[[str, str, list[str]], str]) -> str:
        """An answer to a question about the NPC itself, or to small talk; "" for anything else."""
        me = self.npcs.get(npc_id)
        topic = chat_topic(message)
        if me is None:
            return ""
        if "moves" in me and asks_moves(message):
            return f"{self._voice(npc_id, player, 'moves', pick)} {me['moves']}"
        if not topic:
            return ""
        if topic == "struck":
            return self.struck(npc_id)
        if topic == "passage":
            cfg = self._cfgs.get(npc_id, {})
            if "tier" not in cfg or not cfg.get("is_bandit", True) or "Companion" in str(cfg.get("title", "")):
                return ""
            toll = f"{cfg['toll_count']} {str(cfg['toll_item']).split(':')[-1].replace('_', ' ')}s" if cfg.get("toll_item") else ""
            return self._say(self._passage["toll" if toll else "free"], toll=toll)
        if topic == "wares":
            trades = self._cfgs.get(npc_id, {}).get("trades") or []
            if trades:
                return f"I sell: {', '.join(str(t['label']) for t in trades)}."
            topic = "job"
        if topic in {"job", "past", "how"}:
            return self._say(me.get(topic) or me["job"])
        return self._voice(npc_id, player, topic, pick)

    def _voice(self, npc_id: str, player: str, topic: str, pick: Callable[[str, str, list[str]], str]) -> str:
        return pick(npc_id, f"talk_{topic}", self.voices[self.npcs[npc_id]["voice"]][topic]).replace("{player}", player)

    def heard(self, npc_id: str, player: str, message: str, pick: Callable[[str, str, list[str]], str]) -> str:
        """ "My friend built a house", "I'll dig it myself": it asks for nothing, so he only takes note."""
        return self._voice(npc_id, player, "ack", pick) if npc_id in self.npcs and tells_something(message) else ""

    def unclear(self, npc_id: str, player: str) -> list[str]:
        """What he says when he has not understood."""
        return [s.replace("{player}", player) for s in self.voices[self.npcs[npc_id]["voice"]]["unclear"]]

    def hearsay(self, npc_id: str, player: str, pick: Callable[[str, str, list[str]], str]) -> str:
        """How he begins when he passes on what he knows about somebody."""
        return self._voice(npc_id, player, "hearsay", pick)

    def greeting(self, npc_id: str, player: str, pick: Callable[[str, str, list[str]], str]) -> str:
        return self._voice(npc_id, player, "greet", pick)

    def about(self, npc_id: str) -> str:
        """ "robs travelers on the road ...": the end of a sentence that begins with the name."""
        return self.npcs.get(npc_id, {}).get("does", "")

    def moves(self, npc_id: str) -> str:
        """How an outlaw's strong moves are survived, "" for everybody else."""
        return self.npcs.get(npc_id, {}).get("moves", "")

    def prompt_block(self, npc_id: str) -> str:
        me = self.npcs.get(npc_id)
        if me is None:
            return ""
        own = [self._say(v) for k, v in me.items() if k not in {"voice", "does", "job", "past", "struck"}]
        # The part all NPCs share comes first, so the model server can reuse its cached start of the prompt.
        return "\n".join([
            "KNOWLEDGE (true; use only what answers the player, in your own voice, and never invent numbers beyond it):",
            "Realm: " + " ".join(self._say(e["fact"]) for e in self.realm.values()),
            "People: " + "; ".join(f"{n.split('_')[-1].capitalize()} {v['does']}" for n, v in self.npcs.items()) + ".",
            f"You: {self._say(me['job'])} {' '.join(own)}".rstrip(),
            f"Your past: {me['past']}",
            f"Your end: {self.struck(npc_id)}",
            "", "",
        ])


# Answered also when it is a wish and no question: "follow me", "fix my roof"
_TOLD_ANYWAY = frozenset({"follow", "heal", "hire", "buys", "crops", "repair"})
# Questions only some NPCs have an answer to (their own key in lore.yaml)
_OWN_TOPICS: dict[str, tuple[str, ...]] = {
    # What a hireling can be asked in detail; the narrow ones first
    "duration": ("how long",),
    "treasure": ("treasure", "kho báu"),
    "hint": ("hint", "accurate", "exact", "exactly where", "chính xác"),
    "moving": ("moving villagers", "move villagers", "move villager", "moving a villager", "chuyển villager", "chuyển dân làng", "dời dân làng"),
    "buys": ("buy me", "you buy", "buy for me", "mua giúp", "mua cho", "mua hộ"),
    "share": ("lower fee", "less fee", "fee so high", "lower cut", "too much", "giảm phí", "ăn chặn"),
    "money": ("my money", "my emeralds", "the emeralds", "the money", "tiền của tôi", "tiền đâu", "tiền bán"),
    "saving": ("save a blueprint", "save a design", "save my", "save the", "save a", "save this", "lưu bản vẽ", "lưu mẫu", "lưu công trình"),
    "payment": ("pay you", "do i pay", "can i pay", "your wage", "your pay", "trả công", "trả tiền"),
    "bridges": ("bridge from", "bridges from", "bridges of", "bridges out of", "kinds of bridge", "bridge materials", "cầu bằng"),
    "designs": ("can you build", "could you build", "what can you build", "what designs", "xây được"),
    "feeding": ("feed", "feeding", "pen", "breed", "thú ăn", "cho ăn", "nuôi thú", "chuồng"),
    "bonemeal": ("bone meal", "bonemeal", "bột xương"),
    "cave_hit": ("hit a cave", "into a cave", "find a cave", "gặp hang"),
    "caving": ("caving", "cave trip", "đi hang", "xuống hang"),
    "fortune": ("fortune", "gia tài"),
    "speed": ("how fast", "how quick", "faster", "nhanh hơn", "nhanh cỡ nào", "nhanh không", "tốc độ"),
    "size": ("how wide", "how big", "how high", "how tall", "how long can", "what size", "rộng bao nhiêu", "rộng cỡ nào", "cao bao nhiêu", "kích thước"),
    "limits": ("how big", "how large", "how many chests", "how many fields", "how wide", "maximum", "limit", "tối đa", "bao nhiêu rương", "mấy rương", "mấy ruộng", "bao nhiêu ruộng", "rộng bao nhiêu"),
    "far": ("far away", "other base", "another base", "far chest", "carry stuff", "nhà khác", "căn cứ khác", "ở xa"),
    "full": ("full", "đầy"),
    "range": ("how far can you shoot", "range", "bắn xa", "bắn giỏi"),
    "arrows": ("arrow", "arrows", "mũi tên", "hết tên"),
    "horse": ("horse", "destrier", "steed", "mount", "ngựa"),
    "hunt": ("hunt", "săn"),
    "hire": ("hire you", "thuê bạn", "thuê anh", "thuê ông", "work for me", "join me", "đi làm cho"),
    "outlaws": ("outlaw", "outlaws", "bandit", "bandits", "brigands", "strongest", "cướp"),
    "repair": ("fix", "repair", "mend", "sửa"),
    "price": ("how much", "price", "cost", "giá", "bao nhiêu tiền", "tốn"),
    "heal": ("heal", "healing", "i'm hurt", "i am hurt", "im hurt", "i'm dying", "i need a potion", "give me a potion", "hearts left", "low health", "low hp", "sắp chết", "hồi máu", "chữa", "cứu", "bị thương"),
    "crops": ("can you grow", "do you grow", "plant", "sow", "trồng", "what crops", "which crops", "what can you grow", "what do you grow", "cây gì", "trồng gì", "trồng được"),
    "ores": ("ore", "ores", "quặng"),
    "seed": ("seed", "seeds", "no seeds", "hạt giống"),
    "lava": ("lava", "dung nham"),
    "output": ("where do you put", "where does the", "where is the harvest", "where are my", "nông sản đâu", "đồ đào được", "để ở đâu", "bỏ ở đâu", "cất ở đâu"),
    "torch": ("torch", "torches", "đuốc"),
    "depth": ("diamond", "diamonds", "kim cương", "how deep", "which level", "what level", "best level", "độ sâu", "sâu bao nhiêu", "tầng nào"),
    "places": ("what places", "which places", "where can you", "những nơi nào", "những chỗ nào", "những đâu"),
    "sellable": ("what can you sell", "what do you sell", "which goods", "bán được gì", "bán được những gì", "bán những gì", "bán gì"),
    "brew": ("brew", "pha thuốc", "potion", "nấu thuốc"),
    "curse": ("curse", "cursed", "nguyền"),
    "vip": ("vip", "secret", "hàng hiếm", "hàng cấm", "bí mật"),
    "materials": ("materials", "vật liệu", "nguyên liệu"),
    "follow": ("follow", "come here", "come with me", "come over", "come along", "đi theo", "theo tôi", "theo ta", "lại đây", "qua đây", "đi với tôi"),
}


def asks_weather(message: str) -> bool:
    """ "how is the weather?", "trời hôm nay thế nào": what it is, not a wish to change it."""
    return bool(re.search(
        r"\b(?:what|how) (?:is |s )?the weather\b|\bweather (?:like|today|now)\b|\bis it raining\b|\b(?:troi|thoi tiet) (?:\w+ )*(?:the nao|ra sao|sao)\b"
        r"|\btroi (?:\w+ )*mua (?:khong|chua)$", _clean(strip_tags(message))
    ))


# "đi nào" (come on), "quặng nào cũng lấy" (take any ore), "có gì báo tôi" (tell me if), "đừng đào quặng nào": no question
_ASKS_NOTHING = re.compile(
    r"\b(?:di|lai|thoi|toi|ta|minh|nhe|len|xuong|nhanh|tiep) nao\b|\b(?:nao|gi|sao) (?:cung|nua|thi|nay)\b|\b(?:co|can) gi (?:\w+ )?(?:bao|noi|goi)\b"
    r"|\bkhong sao\b|^(?:thoi )?dung .*"
)


def is_question_like(text: str) -> bool:
    return is_question(text) or bool(re.search(r"\b(?:gi|nao|sao|bao nhieu)\b", _ASKS_NOTHING.sub(" ", _clean(text))))


_STATEMENT = re.compile(
    r"^(?:(?:so|well|and|but|yesterday|today|last night|hom qua|hom nay) )*(?:i|we|he|she|they|it|my|our|his|her|their|the|a|an|this|that|some|people|toi|minh|tao|tui|ban toi|nha toi|de toi|(?:anh|em|chi|con)(?= (?:dang|vua|da|sap)\b)|\w+s) (?:\w+ )+\w+"
)
_WANTS = re.compile(r"\b(?:want|need|wish|would like|d like|help|please|lost|let s|muon|can|giup|cho|hay|mat)\b")


def tells_something(message: str) -> bool:
    """A statement of three words or more that neither asks nor wants anything."""
    text = strip_tags(message)
    plain = _clean(text)
    return bool(_STATEMENT.match(plain)) and not is_question_like(text) and not _WANTS.search(plain)


def asks_moves(message: str) -> bool:
    """ "what are your moves?", "how do I beat Vexia?", "né chiêu đó thế nào": how an outlaw fights and how to live through it."""
    text = strip_tags(message)
    return bool(_ASKS_MOVES.search(_clean(text))) and (is_question_like(text) or bool(_TELLS.search(_clean(text))))


def chat_topic(message: str) -> str:
    """ "past", "joke", "weather" ...: what small talk this is, or "" for none."""
    text = strip_tags(message)
    plain = _clean(text)
    low = text.lower()
    for topic, pattern in _ABOUT_ME:
        if pattern.search(plain) and not any(w in low for w in _REAL_WORD.get(topic, ())) and not (topic == "insult" and _OF_OTHERS.search(plain)):
            return topic
    return ""

