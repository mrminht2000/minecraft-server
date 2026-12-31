"""What every NPC knows about itself, the others and the realm, and its small talk (`personas/lore.yaml`).

The same facts serve twice: as grounding in the language model's prompt, and as the spoken answer without one."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

import yaml

from .personality import spoken_of_himself
from .worker_chat import _clean, is_question, mentions, strip_tags

_YOU_VI = r"(?:ban|co|chi|anh|ong|ngai|bac|cu|thay|nguoi|may|than|ngươi|ba|chu|em)"
# Topics about the NPC itself and small talk, first match wins. Read on text without accents and punctuation.
_ABOUT_ME: tuple[tuple[str, re.Pattern[str]], ...] = tuple((k, re.compile(p)) for k, p in (
    ("passage", r"\b(?:let me (?:pass|go|through)|(?:don t|dont|do not|no) (?:want (?:to|any) )?(?:fight|trouble)|in peace|spare me|toll|tribute|immunity|leave me alone|pay you)\b"
                r"|\b(?:khong (?:muon )?danh|cho (?:toi |ta |minh )?qua|de (?:toi|ta) di|tha cho|tranh duong|dinh chien|lo phi)\b"),
    ("struck", r"\bif (?:you die|you (?:get|are) (?:killed|slain|hurt)|i (?:hit|kill|beat|strike|attack|slay) you)\b|\bwhen you die\b|\bwhat do you drop\b|\byou drop\b"
               r"|\b(?:reward|get) (?:for|if) (?:winning|beating you|i (?:win|beat you))\b"
               rf"|\b{_YOU_VI} nga xuong\b|\bdanh (?:thang|bai) {_YOU_VI}\b|\bgiet (?:duoc )?{_YOU_VI}\b|\b{_YOU_VI} (?:ma )?(?:chet|gap quai|bi giet)\b"),
    # "How much?" alone: what he sells, unless something was named before
    ("price", r"^(?:(?:so|and|then|ok) )?how much(?: (?:is|are) (?:it|that|they|those))?(?: then)?$|^(?:gia )?bao nhieu(?: tien)?(?: vay)?$|^(?:gia|prices?)(?: sao)?$|^is (?:it|this|that|everything) (?:for )?free$|^co mien phi(?: khong)?$"),
    ("wares", r"^(?:i (?:want|would like|d like) to )?(?:buy|sell|trade|mua|ban)$|\bbuy (?:something|stuff)\b|\bmua (?:do|hang|gi)\b|^recommend (?:me )?something$|\bbest (?:thing|ware|item)\b|\bgia ca\b|\bcheapest\b|\bre nhat\b|\bmua duoc (?:nhung )?gi\b|\bwhat can i (?:buy|get)\b|\bprice list\b|\bbang gia\b|\byour prices\b|\bin stock\b|"
              r"(?<!khong )\b(?:ban|co) (?:nhung |cai )?(?:gi|mon gi|do gi)(?: ban)?(?: (?:vay|the|khong|day))?$|\bwhat (?:do|are) you (?:sell|selling|have|trade)\b|\bwares\b|\bfor sale\b"),
    ("job", r"\bwhy (?:do|are|did) you (?:attack|block|rob|stop|hunt|follow|hate)\w*\b|\bsao (?:\w+ )?(?:chan duong|danh|tan cong|cuop)\b|"
            r"\bwho (?:are|r) (?:you|u)\b|\bwhat (?:are|r) (?:you|u)$|\byour name\b|\babout yourself\b|\bintroduce yourself\b|\bwhat (?:do|can|could) you (?:do|build|offer)\b"
            r"|^(?:help|giup(?: toi)?(?: voi)?|tro giup)$|\bhelp me$|\bare you (?:an? |the )?(?:robot|bot|ai|npc|human|real|player|god|witch|wizard|mage|merchant|trader|criminal|knight|ghost|demon|evil|alive|dead)\b|\bdo you exist\b"
            r"|\bhow (?:do|can|should) i use you\b|\bhow can you help\b|\bhow (?:does|do) (?:it|this|that|you) work\b|\bwhat (?:is|s) your (?:job|work|trade)\b"
            rf"|\b{_YOU_VI} (?:la|ten) (?:ai|gi)\b|\bla ai (?:the|vay|day)\b|\b{_YOU_VI} la (?:boss|phu thuy|tho|linh)\b|\bten (?:la )?gi(?: vay| the| nhi)?$"
            rf"|\b{_YOU_VI} (?:(?:co the|biet|dang|xay|nau|giup) )*(?:lam|giup|xay|nau|ban) (?:duoc |cho toi |cai )*(?:(?:nhung )?(?:gi|viec gi)|nghe gi)\b"
            r"|\bgiup (?:duoc )?gi\b|\blam (?:duoc )?(?:nhung )?gi(?: (?:vay|the|cho toi))?$|\blam nghe gi\b|\bgioi thieu\b|\bdung (?:\w+ )?(?:the nao|nhu the nao|lam sao)\b"),
    ("past", r"\byour (?:past|story|childhood)\b|\bwho (?:taught|made|created) you\b|\bhow did you (?:become|get here|end up|start)\b|\bwhere (?:are|do) you (?:from|come from)\b|\bbefore this\b|\bwhere (?:did you (?:learn|grow)|do you live|is your home)\b|\bsinh ra o\b"
             r"|\bhow long have you\b|\bwhy did you become\b|\bhow old are you\b|\bhave you (?:ever|seen|been)\b|\bwhat happened to you\b"
             rf"|\bqua khu\b|\btu dau (?:toi|den)\b|\blau chua\b|\bbao nhieu tuoi\b|\bsong bao lau\b|\bxay ra voi {_YOU_VI}\b|\btung (?:\w+ )+chua\b|\b{_YOU_VI} que o\b"),
    ("family", r"\b(?:married|wife|husband|girlfriend|boyfriend|(?:any|your) (?:friends?|family|kids|children|brothers?|sisters?))\b|\bmarry me\b|\b(?:nguoi yeu|vo con|co vo|co chong|gia dinh|ban be)\b"),
    ("comfort", r"\bi (?:am|m|feel) (?:so |very |really )?(?:sad|bored|lonely|tired|down|scared)\b|\b(?:toi|minh|tui|em|ta) (?:dang )?(?:buon|chan|met|so|co don)\b|\bchan (?:qua|ghe|the)\b|\bbuon qua\b"),
    ("joke", r"\bjokes?\b|\bfunny\b|\bmake me laugh\b|\bchuyen (?:cuoi|vui|hai)\b|\bke chuyen\b"),
    ("thanks", r"\bthanks?\b|\bthank (?:you|u)\b|^(?:ty|thx|tks|tysm)\b|\bcam on\b|\bcam ta\b"),
    ("sorry", r"\b(?:sorry|i apologi[sz]e|my apologies|forgive me|xin loi|tha loi|tha thu)\b"),
    ("feeling", r"\bhow (?:are|r) (?:you|u)\b|\bhow (?:was|is|s) (?:your|the) (?:day|night)\b|\bhow (?:is|s) (?:business|life|it going)\b|\bare you (?:ok|okay|happy|sad|tired|lonely|bored|angry|well)\b"
                rf"|\b{_YOU_VI} (?:\w+ )?(?:thay the nao|co (?:khoe|met|vui|buon|co don|chan)|khoe khong|on khong)\b|\bkhoe khong\b|^hom nay (?:the nao|ra sao|sao)(?: roi)?$|\bmet khong\b|\bbuon ngu\b"),
    ("food", r"\b(?:hungry|eat|food|drink|beer|ale|dinner|breakfast|lunch|cook)\b|\b(?:do an|nau an)\b|\b(?:doi|an (?:gi|com|chua|banh|khong)|uong|bia|ruou|nau mon)\b"),
    ("weather", r"\b(?:weather|rain|raining|rainy|sunny|snow|snowing|storm|cold today|hot today)\b|\btroi (?:\w+ )*(?:mua|nang|dep|nong|lanh|toi)\b|\bmua (?:roi|to|qua|hoai)\b|\bthoi tiet\b|\btroi (?:\w+ )*(?:the nao|ra sao|sao)\b|\b(?:nong|lanh) (?:qua|ghe|nhi|the)\b|\b(?:moon|starry|sunset|sunrise|trang (?:\w+ )*(?:dep|sang|tron))\b"),
    ("insult", r"\b(?:curse|damn) you\b|\byour? (?:\w+ )?(?:\w+ )?(?:is |are )?(?:a )?(?:cheater|terrible|awful|disgusting|scammer|liar|thief|the worst)\b|\b(?:scammer|stupid|useless|idiot|ugly|dumb|trash|noob|loser|coward|hate you|worthless|you suck|smell|crazy|madman)\b|(?<!buon )(?<!di )\bngu\b(?! (?:ngon|day|di)\b)|\b(?:do ngu|do dien|khung|vo dung|luoi|xau (?:qua|the|vai|hoac)|do te|dang ghet|hen nhat)\b"),
    ("praise", r"\b(?:amazing|awesome|beautiful|handsome|good job|well done|great work|great job|nice (?!to|if)\w+|respect you|impressive|(?:so|very|are) kind|i like you|love you|you are (?:great|cool|strong|the best))\b"
               r"|\b(?:gioi (?:qua|that|the|ghe)|hay lam|gon qua|thom qua|dep (?:qua|the)|xinh|dep trai|dep gai|tuyet voi|lam tot lam|lam tot qua|qua gioi|ngau qua)\b"),
    ("opinion", rf"\b(?:do you (?:like|love|enjoy|fear|prefer)|are you afraid|your favou?rite|what do you (?:like|think|love|fear))\b|\b{_YOU_VI} (?:co )?(?:thich|so|giau)\b"),
    ("bye", r"\b(?:bye|goodbye|farewell|see (?:you|ya|u)|good night|gotta go)\b|\btam biet\b|\bhen gap lai\b|\bdi day\b|\bngu ngon\b"),
    ("greet", r"^(?:(?:oh|hey|well) )?(?:hi|hello|hey|yo|hail|ahoy|greetings|howdy|sup|good (?:morning|evening|day|afternoon)|well met)\b|^(?:xin |kinh )?chao\b|^(?:alo|e)\b$|^are you (?:there|listening)$|\bcan you (?:see|hear) me\b|\bnghe (?:toi |con |minh )?khong$|^(?:con|em|toi|minh|chau) chao\b|^(?:\w+ ){1,3}oi(?: cho (?:\w+ )?hoi)?$"),
))
# Without its accents these are other words: "đói" (hungry) is not "đôi", "ngủ" (sleep) is not "ngu".
_REAL_WORD = {"insult": ("ngủ", "ngũ", "ngự", "xấu hổ"), "comfort": ("chân", "chặn", "bạn"), "food": ("đôi", "đối", "đợi", "đội", "mua ăn")}


class Lore:
    def __init__(self, data: dict[str, Any], cfgs: dict[str, dict[str, Any]], facts: dict[str, Any]) -> None:
        self.npcs: dict[str, dict[str, str]] = data["npcs"]
        self.realm: dict[str, dict[str, Any]] = data["realm"]
        self.voices: dict[str, dict[str, list[str]]] = data["voices"]
        self._passage: dict[str, str] = data["passage"]
        self._struck: dict[str, str] = data["struck"]
        self.remarks: dict[str, dict[str, list[str]]] = data["remarks"]
        self.wares: dict[str, str] = data.get("wares") or {}
        self._topics: dict[str, dict[str, dict[str, Any]]] = data.get("topics") or {}
        self._cfgs = cfgs
        self._facts = facts

    @classmethod
    def load(cls, path: Path, cfgs: dict[str, dict[str, Any]], facts: dict[str, Any]) -> Lore:
        return cls(yaml.safe_load(path.read_text(encoding="utf-8")), cfgs, facts)

    def _say(self, text: str, **more: Any) -> str:
        return text.format_map({**self._facts, **more})

    def kind(self, npc_id: str) -> str:
        cfg = self._cfgs.get(npc_id, {})
        if npc_id == "god_aetherion":
            return "god"
        if npc_id == "bram" or not cfg:
            return "worker"
        if "trades" in cfg:  # before the title: Captain Thorne hires out companions and is none
            return "merchant"
        if "Companion" in str(cfg.get("title", "")):
            return "fighter"
        return "outlaw" if cfg.get("is_bandit", True) else "friend"

    def struck(self, npc_id: str) -> str:
        """What happens when this NPC is beaten."""
        own, cfg, kind = self.npcs[npc_id].get("struck"), self._cfgs.get(npc_id, {}), self.kind(npc_id)
        if own:
            return own
        gear = [str(g["item"]).split(":")[-1].split("[")[0].replace("_", " ") for g in cfg.get("gear_drops") or []]
        return self._say(self._struck[kind], gear=", ".join(gear[:4]) or "what I wear", bounty=3 * int(cfg.get("tier") or 1))

    def rule(self, npc_id: str, message: str, **live: Any) -> str:
        """The fact this question is about, in the NPC's own words where it has some; "" when it is about no rule."""
        text = strip_tags(message)
        me = self.npcs.get(npc_id)
        if me is None:
            return ""
        for topic, words in _OWN_TOPICS.items():
            if topic in me and (topic in {"follow", "heal"} or is_question_like(text) or mentions(text, "about")) and mentions(text, *words):
                return self._say(me[topic], **live)
        for entry in self._topics.get(npc_id, {}).values():
            if mentions(text, *entry["triggers"]):
                return self._say(entry["fact"], **live)
        kinds = {self.kind(npc_id)}
        if npc_id == "thorne" or mentions(text, *(n for n in self.npcs if self.kind(n) == "fighter"), "fighter", "fighters", "companion", "companions", "mercenary"):
            kinds.add("fighter")
        for topic, entry in self.realm.items():
            if kinds & set(entry.get("of") or kinds) and mentions(text, *entry["triggers"]):
                return self._say(me.get(topic) or entry["fact"], **live)
        return ""

    def talk(self, npc_id: str, player: str, message: str, pick: Callable[[str, str, list[str]], str]) -> str:
        """An answer to a question about the NPC itself, or to small talk; "" for anything else."""
        me = self.npcs.get(npc_id)
        plain = _clean(strip_tags(message))
        name = npc_id.split("_")[-1]
        topic = chat_topic(message) or ("greet" if plain in {"", name, f"{name} oi"} else "")
        if not topic and name in plain.split() and (is_question_like(message) or "about" in plain.split() or "ke ve" in plain):
            topic = "job"  # "what do you know about Barnaby?", said to Barnaby
        if me is None or not topic:
            return ""
        if topic == "struck":
            return self.struck(npc_id)
        if topic == "passage":
            cfg = self._cfgs.get(npc_id, {})
            if "tier" not in cfg or not cfg.get("is_bandit", True) or "Companion" in str(cfg.get("title", "")):
                return ""
            toll = f"{cfg['toll_count']} {str(cfg['toll_item']).split(':')[-1].replace('_', ' ')}s" if cfg.get("toll_item") else ""
            return self._say(self._passage["toll" if toll else "free"], toll=toll)
        if topic in {"wares", "price"}:
            trades = self._cfgs.get(npc_id, {}).get("trades") or []
            if trades:
                return f"I sell: {', '.join(str(t['label']) for t in trades)}."
            topic = topic if topic in me else "job"
        if topic in me:
            return self._say(me[topic])
        return pick(npc_id, f"talk_{topic}", self.voices[me["voice"]][topic]).replace("{player}", player)

    def greeting(self, npc_id: str, player: str, pick: Callable[[str, str, list[str]], str]) -> str:
        return pick(npc_id, "talk_greet", self.voices[self.npcs[npc_id]["voice"]]["greet"]).replace("{player}", player)

    def heard(self, npc_id: str) -> list[str]:
        """What he says to a remark that asks for nothing."""
        return self.voices[self.npcs[npc_id]["voice"]]["heard"]

    def hearsay(self, npc_id: str, other: str, name: str, player: str, pick: Callable[[str, str, list[str]], str]) -> str:
        """What this NPC has to tell about another one, in his own voice: known on his own side, a rumour about the other."""
        shady = self.kind(npc_id) == "outlaw", self.kind(other) == "outlaw"
        way = "knows" if shady[0] == shady[1] else "rumor"
        line = pick(npc_id, f"talk_{way}", self.voices[self.npcs[npc_id]["voice"]][way])
        return line.format(name=name, does=self.about(other), player=player)

    def about(self, npc_id: str) -> str:
        """ "robs travelers on the road ...": the end of a sentence that begins with the name."""
        return self.npcs.get(npc_id, {}).get("does", "")

    def prompt_block(self, npc_id: str) -> str:
        me = self.npcs.get(npc_id)
        if me is None:
            return ""
        own = [self._say(v) for k, v in me.items() if k not in {"voice", "does", "job", "past", "struck"}]
        own += [self._say(t["fact"]) for t in self._topics.get(npc_id, {}).values()]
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


# Questions only some NPCs have an answer to (their own key in lore.yaml)
_OWN_TOPICS: dict[str, tuple[str, ...]] = {
    "price": ("how much", "price", "cost", "giá", "bao nhiêu tiền", "tốn"),
    "heal": ("heal", "hồi máu", "chữa", "cứu"),
    "crops": ("what crops", "which crops", "what can you grow", "what do you grow", "cây gì", "trồng gì", "trồng được"),
    "ores": ("ore", "ores", "quặng"),
    "seed": ("seed", "seeds", "hạt giống"),
    "lava": ("lava", "dung nham"),
    "output": ("where do you put", "where does the", "đồ đào được", "để ở đâu", "bỏ ở đâu", "cất ở đâu"),
    "torch": ("torch", "torches", "đuốc"),
    "depth": ("diamond", "diamonds", "kim cương", "how deep", "độ sâu", "sâu bao nhiêu"),
    "places": ("what places", "which places", "where can you", "những nơi nào", "những chỗ nào", "những đâu"),
    "sellable": ("what can you sell", "what do you sell", "which goods", "bán được gì", "bán những gì", "bán gì"),
    "brew": ("brew", "pha thuốc", "potion", "nấu thuốc"),
    "curse": ("curse", "cursed", "nguyền"),
    "vip": ("vip", "secret", "hàng hiếm", "hàng cấm", "bí mật"),
    "materials": ("materials", "vật liệu", "nguyên liệu"),
    "follow": ("follow", "đi theo", "theo tôi", "theo ta"),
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


def chat_topic(message: str) -> str:
    """ "past", "joke", "weather" ...: what small talk this is, or "" for none."""
    text = strip_tags(message)
    plain = _clean(text)
    low = text.lower()
    for topic, pattern in _ABOUT_ME:
        if topic == "insult" and spoken_of_himself(text):
            continue
        if pattern.search(plain) and not any(w in low for w in _REAL_WORD.get(topic, ())):
            return topic
    return ""

