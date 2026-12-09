"""PES 2013 commentary & callname engine (doc 22 & doc 29 of pes-2013-conocimietnos).

Reads:
  - dt0f.img #3003..#3012: Player callname tables (callname_id, display name, Pass/Shot ADX slots)
  - dt0f.img #3013..#3022: Commentary event trees (92 match event categories, 14 special player groups, 11 special team groups)
  - dt0f.img #3023..#3032: Team callname tables (team_id -> up to 14 ADX clip variants)
  - dt00_<lang>.img (+ afs2fs overrides): CRI ADX 4-bit ADPCM audio clips

Provides:
  - Pure-Python CRI ADX <-> 16-bit PCM WAV decoder & encoder (no ffmpeg required)
  - Instant async Windows audio preview via winsound
  - Non-destructive clip replacement via Kitserver 13 afs2fs (dt00_<lang>.img/unnamed_<id>.adx)
  - Player callname ID read/write in EDIT.bin (offset 112 u32)
"""

from dataclasses import dataclass, field
import io
import math
import os
import shutil
import struct
import time
import wave

import numpy as np

from . import afs

try:
    import winsound
except ImportError:
    winsound = None


@dataclass(frozen=True)
class CommentaryLang:
    index: int
    code: str
    label: str

    @property
    def player_entry(self):
        return 3003 + self.index

    @property
    def event_entry(self):
        return 3013 + self.index

    @property
    def team_entry(self):
        return 3023 + self.index

    @property
    def audio_img(self):
        return "dt00_%s.img" % self.code

    def display(self):
        return "%s (%s)" % (self.label, self.audio_img)


# The 10 PES 2013 commentary languages in exact dt0f.img alphabetical order (doc 29)
LANGS = (
    CommentaryLang(0, "b", "Portuguese (Brazil)"),
    CommentaryLang(1, "e", "English"),
    CommentaryLang(2, "f", "French"),
    CommentaryLang(3, "g", "German"),
    CommentaryLang(4, "h", "Greek"),
    CommentaryLang(5, "i", "Italian"),
    CommentaryLang(6, "j", "Japanese"),
    CommentaryLang(7, "m", "Spanish (LatAm)"),
    CommentaryLang(8, "p", "Portuguese"),
    CommentaryLang(9, "s", "Spanish (Spain)"),
)


def installed_langs(game_dir):
    """Return CommentaryLangs whose dt00_<lang>.img exists in <game_dir>/img (or all 10 if none found)."""
    found = []
    if game_dir:
        img_dir = os.path.join(game_dir, "img")
        for lg in LANGS:
            if os.path.isfile(os.path.join(img_dir, lg.audio_img)):
                found.append(lg)
    return found if found else list(LANGS)


def preferred_lang(langs):
    for code in ("s", "m", "e"):
        for lg in langs:
            if lg.code == code:
                return lg
    return langs[0] if langs else LANGS[9]


# ------------------------------------------------------------------ CRI ADX Codec (pure Python/numpy)

def _adx_coefs(sample_rate, cutoff):
    a = math.sqrt(2.0) - math.cos(2.0 * math.pi * cutoff / max(sample_rate, 1))
    b = math.sqrt(2.0) - 1.0
    c = (a - math.sqrt(max(0.0, (a + b) * (a - b)))) / b
    return int(math.floor(c * 8192.0)), int(math.floor(-(c * c) * 4096.0))


def adx_info(adx_bytes):
    """Fast header-only inspection of a CRI ADX clip -> (sample_rate, channels, total_samples, duration_sec)."""
    if not adx_bytes or len(adx_bytes) < 20 or adx_bytes[0] != 0x80 or adx_bytes[1] != 0x00:
        return 0, 0, 0, 0.0
    ch = adx_bytes[7]
    sr, n_samp = struct.unpack_from(">II", adx_bytes, 8)
    dur = (n_samp / sr) if sr > 0 else 0.0
    return sr, ch, n_samp, dur


def decode_adx_pcm(adx_bytes):
    """Decode a CRI ADX 4-bit ADPCM buffer -> (sample_rate, channels, int16 numpy array)."""
    if not adx_bytes or len(adx_bytes) < 24 or adx_bytes[0] != 0x80 or adx_bytes[1] != 0x00:
        raise ValueError("Not a CRI ADX audio clip.")
    data_off = struct.unpack_from(">H", adx_bytes, 2)[0] + 4
    enc_type, block_size, bit_depth, channels = adx_bytes[4], adx_bytes[5], adx_bytes[6], adx_bytes[7]
    sample_rate, total_samples = struct.unpack_from(">II", adx_bytes, 8)
    cutoff = struct.unpack_from(">H", adx_bytes, 16)[0]
    if enc_type != 3 or bit_depth != 4 or block_size < 4 or channels not in (1, 2) or sample_rate <= 0:
        raise ValueError("Unsupported ADX format (type=%d, ch=%d, bits=%d)." % (enc_type, channels, bit_depth))
    if data_off >= len(adx_bytes) or total_samples <= 0:
        raise ValueError("Empty or truncated ADX clip.")

    coef1, coef2 = _adx_coefs(sample_rate, cutoff)
    spb = (block_size - 2) * 2
    stride = block_size * channels
    n_blocks = min((len(adx_bytes) - data_off) // stride, (total_samples + spb - 1) // spb)
    if n_blocks <= 0:
        raise ValueError("Truncated ADX stream.")

    raw = np.frombuffer(adx_bytes, dtype=np.uint8, count=n_blocks * stride, offset=data_off)
    raw = raw.reshape(n_blocks, channels, block_size)

    # Extract big-endian scales + signed 4-bit nibbles vectorized
    scales = ((raw[:, :, 0].astype(np.int32) << 8) | raw[:, :, 1].astype(np.int32)) + 1
    payload = raw[:, :, 2:]
    hi = (payload >> 4).astype(np.int32)
    lo = (payload & 0x0F).astype(np.int32)
    hi = np.where(hi >= 8, hi - 16, hi)
    lo = np.where(lo >= 8, lo - 16, lo)
    nibbles = np.empty((n_blocks, channels, spb), dtype=np.int32)
    nibbles[:, :, 0::2] = hi
    nibbles[:, :, 1::2] = lo
    deltas = (nibbles * scales[:, :, None]).transpose(1, 0, 2).reshape(channels, n_blocks * spb)

    out_len = min(total_samples, n_blocks * spb)
    out = np.empty((channels, out_len), dtype=np.int16)
    for ch in range(channels):
        p1 = 0
        p2 = 0
        dch = deltas[ch].tolist()
        och = [0] * out_len
        for i in range(out_len):
            s = dch[i] + ((coef1 * p1 + coef2 * p2) >> 12)
            if s > 32767:
                s = 32767
            elif s < -32768:
                s = -32768
            p2 = p1
            p1 = s
            och[i] = s
        out[ch] = np.asarray(och, dtype=np.int16)

    if channels == 1:
        interleaved = out[0]
    else:
        interleaved = np.empty(out_len * 2, dtype=np.int16)
        interleaved[0::2] = out[0]
        interleaved[1::2] = out[1]
    return sample_rate, channels, interleaved


def decode_adx_to_wav(adx_bytes):
    """Decode CRI ADX bytes -> RIFF WAV bytes (16-bit signed PCM)."""
    sr, ch, pcm = decode_adx_pcm(adx_bytes)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(ch)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.astype("<i2").tobytes())
    return buf.getvalue()


def encode_pcm_to_adx(samples_i16, sample_rate=24000, cutoff=500):
    """Encode 1D mono int16 samples -> standard CRI ADX v3 (4-bit ADPCM, 18-byte blocks)."""
    samps = np.asarray(samples_i16, dtype=np.int32).ravel()
    total = int(samps.size)
    if total <= 0:
        raise ValueError("Cannot encode empty audio.")
    block_size = 18
    spb = 32
    data_off = 32
    coef1, coef2 = _adx_coefs(sample_rate, cutoff)
    n_blocks = (total + spb - 1) // spb
    out = bytearray(data_off + n_blocks * block_size + block_size)

    # CRI ADX v3 header (big-endian)
    out[0] = 0x80
    out[1] = 0x00
    struct.pack_into(">H", out, 2, data_off - 4)
    out[4] = 3
    out[5] = block_size
    out[6] = 4
    out[7] = 1
    struct.pack_into(">II", out, 8, int(sample_rate), total)
    struct.pack_into(">H", out, 16, cutoff)
    out[18] = 3
    out[19] = 0
    out[data_off - 6:data_off] = b"(c)CRI"

    s_list = samps.tolist()
    s1 = s2 = 0
    for blk in range(n_blocks):
        base = blk * spb
        t1, t2 = s1, s2
        max_err = 0
        for i in range(spb):
            target = s_list[base + i] if base + i < total else 0
            pred = (coef1 * t1 + coef2 * t2) >> 12
            err = abs(target - pred)
            if err > max_err:
                max_err = err
            t2 = t1
            t1 = target
        scale = max(1, min(0x7FFF, (max_err + 6) // 7))
        foff = data_off + blk * block_size
        struct.pack_into(">H", out, foff, scale - 1)

        nibs = [0] * spb
        for i in range(spb):
            target = s_list[base + i] if base + i < total else 0
            pred = (coef1 * s1 + coef2 * s2) >> 12
            nib = int(round((target - pred) / scale))
            if nib > 7:
                nib = 7
            elif nib < -8:
                nib = -8
            samp = nib * scale + pred
            if samp > 32767:
                samp = 32767
            elif samp < -32768:
                samp = -32768
            s2 = s1
            s1 = samp
            nibs[i] = nib & 0x0F
        for i in range(16):
            out[foff + 2 + i] = (nibs[i * 2] << 4) | nibs[i * 2 + 1]

    # End-of-stream marker
    end_off = data_off + n_blocks * block_size
    out[end_off] = 0x80
    out[end_off + 1] = 0x01
    struct.pack_into(">H", out, end_off + 2, 14)
    return bytes(out)


def encode_wav_to_adx(wav_bytes, target_rate=24000):
    """Convert any 8/16/24-bit PCM WAV bytes into 24,000 Hz mono CRI ADX bytes."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)
    if n_frames <= 0:
        raise ValueError("WAV file contains no audio frames.")
    if sw == 1:
        arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.int32) - 128) << 8
    elif sw == 2:
        arr = np.frombuffer(raw, dtype="<i2").astype(np.int32)
    elif sw == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        v = b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16)
        v = np.where(v >= 0x800000, v - 0x1000000, v)
        arr = v >> 8
    else:
        raise ValueError("Unsupported WAV sample width (%d bytes; use 16-bit PCM WAV)." % sw)

    if ch > 1:
        mono = arr.reshape(-1, ch).mean(axis=1)
    else:
        mono = arr.astype(np.float64)

    if sr != target_rate and mono.size >= 2:
        out_len = max(1, int(round(mono.size * (target_rate / float(sr)))))
        xp = np.linspace(0.0, mono.size - 1, out_len)
        mono = np.interp(xp, np.arange(mono.size), mono)
    return encode_pcm_to_adx(np.clip(np.round(mono), -32768, 32767).astype(np.int16), target_rate)


def load_or_encode_adx(path):
    """Load an .adx file (validated) or encode a .wav file into PES 2013 24 kHz mono CRI ADX."""
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) >= 24 and raw[0] == 0x80 and raw[1] == 0x00:
        decode_adx_pcm(raw)
        return raw
    return encode_wav_to_adx(raw)


_play_file = None


def _drop_play_file():
    global _play_file
    if _play_file:
        try:
            os.remove(_play_file)
        except OSError:
            pass
        _play_file = None


def play_adx(adx_bytes):
    """Play a CRI ADX buffer asynchronously on Windows (via winsound).

    winsound refuses SND_ASYNC together with SND_MEMORY ("Cannot play asynchronously from memory"), so the WAV
    goes to a temporary file that is deleted when the next clip starts or the sound is stopped.
    """
    global _play_file
    wav_bytes = decode_adx_to_wav(adx_bytes)
    if winsound is None:
        raise RuntimeError("Audio playback is only supported on Windows.")
    winsound.PlaySound(None, 0)
    _drop_play_file()
    import tempfile
    fd, path = tempfile.mkstemp(prefix="otpe-clip-", suffix=".wav")
    with os.fdopen(fd, "wb") as f:
        f.write(wav_bytes)
    _play_file = path
    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)


def stop_audio():
    if winsound is not None:
        try:
            winsound.PlaySound(None, 0)
        except Exception:
            pass
    _drop_play_file()


# ------------------------------------------------------------------ EDIT.bin Callname ID (offset 112 u32)

CALLNAME_OFF = 112


def get_player_callname(eb, pid):
    """Read the u32 Callname ID at offset 112 of player `pid` in EDIT.bin (doc 29)."""
    return struct.unpack_from("<I", eb.data, eb.padr(pid) + CALLNAME_OFF)[0]


def set_player_callname(eb, pid, callname_id):
    """Write the u32 Callname ID at offset 112 of player `pid` in EDIT.bin (doc 29)."""
    struct.pack_into("<I", eb.data, eb.padr(pid) + CALLNAME_OFF, int(callname_id) & 0xFFFFFFFF)


# ------------------------------------------------------------------ dt0f.img Parsers (#3003..#3032)

@dataclass
class PlayerCallname:
    callname_id: int
    name: str
    slots: tuple            # 6 ints: slots[0]=Pass, slots[3]=Shot attempt

    @property
    def pass_adx(self):
        return self.slots[0]

    @property
    def shot_adx(self):
        return self.slots[3]

    @property
    def clips(self):
        return [x for x in self.slots if x > 0]


@dataclass
class TeamCallname:
    team_id: int
    clips: list             # unique non-zero ADX IDs


@dataclass
class EventCategory:
    root_index: int         # 0..116
    kind: str               # "match", "player_special", "team_special"
    group_id: int           # e2/e1 group ID for player_special/team_special, else root_index
    label: str
    clips: list = field(default_factory=list)            # sorted unique ADX IDs
    clip_owners: dict = field(default_factory=dict)      # adx_id -> target_id (player_id or team_id) for special groups
    clip_speakers: dict = field(default_factory=dict)    # adx_id -> speaker channel (0 or 1)


def parse_player_callnames(raw_entry):
    """Parse dt0f.img #3003..#3012 -> [PlayerCallname]."""
    dec, _ = afs.unpack_entry(raw_entry)
    c = afs.Container(dec)
    if len(c.items) < 2:
        raise ValueError("Not a player callname container.")
    b = c.items[1][1]
    cnt = struct.unpack_from("<I", b, 0)[0]
    if cnt <= 0 or 4 + cnt * 88 > len(b):
        raise ValueError("Invalid player callname count %d." % cnt)
    out = []
    for i in range(cnt):
        o = 4 + i * 88
        cid = struct.unpack_from("<I", b, o)[0]
        slots = struct.unpack_from("<6I", b, o + 4)
        nm = b[o + 28:o + 88].split(b"\x00", 1)[0].decode("utf-8", "replace").strip()
        out.append(PlayerCallname(callname_id=cid, name=nm, slots=slots))
    return out


def parse_team_callnames(raw_entry):
    """Parse dt0f.img #3023..#3032 -> [TeamCallname]."""
    dec, _ = afs.unpack_entry(raw_entry)
    c = afs.Container(dec)
    if not c.items:
        raise ValueError("Not a team callname container.")
    b = c.items[0][1]
    cnt = struct.unpack_from("<I", b, 0)[0]
    if cnt <= 0 or 4 + cnt * 60 > len(b):
        raise ValueError("Invalid team callname count %d." % cnt)
    out = []
    for i in range(cnt):
        vals = struct.unpack_from("<15I", b, 4 + i * 60)
        tid = vals[0]
        clips = []
        for v in vals[1:]:
            if v > 0 and v not in clips:
                clips.append(v)
        out.append(TeamCallname(team_id=tid, clips=clips))
    return out


def _parse_id_group_map(buf):
    """Parse dt0f #3013..#3022 item[1] (teams) or item[2] (players) -> (group_order, {grp: [target_id]})."""
    u = struct.unpack_from("<%dI" % (len(buf) // 4), buf, 0)
    order, grps = [], {}
    for i in range(0, max(0, len(u) - 2), 2):
        grp = u[i] & 0xFFFF
        target = u[i + 1]
        if grp not in grps:
            order.append(grp)
            grps[grp] = []
        grps[grp].append(target)
    return order, grps


def parse_commentary_events(raw_entry, max_adx=30000):
    """Parse dt0f.img #3013..#3022 -> [EventCategory] (92 match events, 14 player specials, 11 team specials)."""
    dec, _ = afs.unpack_entry(raw_entry)
    c = afs.Container(dec)
    if len(c.items) < 3:
        raise ValueError("Not a commentary event container.")
    e0, e1, e2 = c.items[0][1], c.items[1][1], c.items[2][1]
    u0 = struct.unpack_from("<%dI" % (len(e0) // 4), e0, 0)

    # Tail root table: contiguous valid aligned byte offsets at the end of e0
    t_start = len(u0) - 1
    while t_start > 0 and 0 < u0[t_start - 1] < len(e0) and (u0[t_start - 1] % 4 == 0):
        t_start -= 1
    roots = list(u0[t_start:])

    o1, g1 = _parse_id_group_map(e1)
    o2, g2 = _parse_id_group_map(e2)
    n_roots = len(roots)
    e1_start = n_roots - len(o1)
    e2_start = e1_start - len(o2)

    def _collect_node(node_off):
        clips, spk = set(), {}
        stack = [node_off]
        seen = set()
        while stack:
            no = stack.pop()
            if no in seen or no + 32 > len(e0):
                continue
            seen.add(no)
            ptr, _, f2, _, _, _, _, cw = struct.unpack_from("<8I", e0, no)
            cnt = cw & 0xFFFF
            if f2 & 0x0800:
                for k in range(cnt):
                    p = ptr + k * 4
                    if p + 4 <= len(e0):
                        stack.append(struct.unpack_from("<I", e0, p)[0])
            else:
                for k in range(cnt):
                    p = ptr + k * 8
                    if p + 8 <= len(e0):
                        rec_ptr = struct.unpack_from("<I", e0, p)[0]
                        if rec_ptr + 20 <= len(e0):
                            adx_id, _, _, r3, _ = struct.unpack_from("<5I", e0, rec_ptr)
                            if 1 <= adx_id < max_adx:
                                clips.add(adx_id)
                                spk[adx_id] = (r3 >> 24) & 0xFF
        return sorted(clips), spk

    cats = []
    for ri, roff in enumerate(roots):
        if ri < e2_start:
            clips, spk = _collect_node(roff)
            cats.append(EventCategory(
                root_index=ri, kind="match", group_id=ri,
                label="Match Event #%02d" % ri, clips=clips, clip_speakers=spk,
            ))
        elif ri < e1_start:
            gi = ri - e2_start
            grp = o2[gi]
            pids = g2[grp]
            rptr, _, f2, _, _, _, _, cw = struct.unpack_from("<8I", e0, roff)
            cnt = cw & 0xFFFF
            all_clips, owners, spk = set(), {}, {}
            if (f2 & 0x0800) and cnt == len(pids):
                for k, pid in enumerate(pids):
                    ch = struct.unpack_from("<I", e0, rptr + k * 4)[0]
                    c_list, s_map = _collect_node(ch)
                    for aid in c_list:
                        all_clips.add(aid)
                        owners[aid] = pid
                        spk[aid] = s_map.get(aid, 0)
            else:
                cl, spk = _collect_node(roff)
                all_clips.update(cl)
            lbl = ("Player Special #%02d (Goalkeepers)" % grp) if grp == 6 else ("Player Special #%02d" % grp)
            cats.append(EventCategory(
                root_index=ri, kind="player_special", group_id=grp, label=lbl,
                clips=sorted(all_clips), clip_owners=owners, clip_speakers=spk,
            ))
        else:
            gi = ri - e1_start
            grp = o1[gi]
            tids = g1[grp]
            rptr, _, f2, _, _, _, _, cw = struct.unpack_from("<8I", e0, roff)
            cnt = cw & 0xFFFF
            all_clips, owners, spk = set(), {}, {}
            if (f2 & 0x0800) and cnt == len(tids):
                for k, tid in enumerate(tids):
                    ch = struct.unpack_from("<I", e0, rptr + k * 4)[0]
                    c_list, s_map = _collect_node(ch)
                    for aid in c_list:
                        all_clips.add(aid)
                        owners[aid] = tid
                        spk[aid] = s_map.get(aid, 0)
            else:
                cl, spk = _collect_node(roff)
                all_clips.update(cl)
            cats.append(EventCategory(
                root_index=ri, kind="team_special", group_id=grp,
                label="Team Special #%02d" % grp,
                clips=sorted(all_clips), clip_owners=owners, clip_speakers=spk,
            ))
    return cats


# ------------------------------------------------------------------ Full Commentary Catalog + AFS Reader

def _read_dt0f_entry(game_dir, entry):
    ov = afs.afs2fs_file(game_dir, "dt0f.img", entry) if game_dir else None
    if ov and os.path.isfile(ov):
        with open(ov, "rb") as f:
            return f.read()
    dt0f = afs.find_dlc("dt0f.img") or (os.path.join(game_dir, "img", "dt0f.img") if game_dir else None)
    if not dt0f or not os.path.isfile(dt0f):
        raise FileNotFoundError("dt0f.img not found in DLC or PES 2013 img folder.")
    raw = afs.read_img_entry(dt0f, entry)
    if not raw:
        raise ValueError("dt0f.img entry #%d is empty or missing." % entry)
    return raw


class CommentaryCatalog:
    """Loaded commentary & callname database for one PES 2013 language (dt0f.img + dt00_<lang>.img)."""

    def __init__(self, game_dir, lang):
        self.game_dir = game_dir
        self.lang = lang
        self.audio_path = os.path.join(game_dir, "img", lang.audio_img) if game_dir else ""
        self.toc = []  # [(offset, size)] for dt00_<lang>.img

        if self.audio_path and os.path.isfile(self.audio_path):
            with open(self.audio_path, "rb") as f:
                hdr = f.read(8)
                if hdr[:4] == b"AFS\x00":
                    cnt = struct.unpack_from("<I", hdr, 4)[0]
                    raw_toc = struct.unpack("<%dI" % (cnt * 2), f.read(cnt * 8))
                    self.toc = [(raw_toc[2 * i], raw_toc[2 * i + 1]) for i in range(cnt)]

        max_adx = max(len(self.toc), 20000)
        self.players = parse_player_callnames(_read_dt0f_entry(game_dir, lang.player_entry))
        self.players_by_id = {p.callname_id: p for p in self.players}
        self.teams = parse_team_callnames(_read_dt0f_entry(game_dir, lang.team_entry))
        self.teams_by_id = {t.team_id: t for t in self.teams}
        self.events = parse_commentary_events(_read_dt0f_entry(game_dir, lang.event_entry), max_adx=max_adx)

        # Reverse index: adx_id -> [description tags]
        self.clip_tags = {}
        for p in self.players:
            if p.pass_adx:
                self.clip_tags.setdefault(p.pass_adx, []).append("Player Pass: %s (ID %d)" % (p.name, p.callname_id))
            if p.shot_adx:
                self.clip_tags.setdefault(p.shot_adx, []).append("Player Shot: %s (ID %d)" % (p.name, p.callname_id))
        for t in self.teams:
            for aid in t.clips:
                self.clip_tags.setdefault(aid, []).append("Team Callname (Team ID %d)" % t.team_id)
        for ev in self.events:
            for aid in ev.clips:
                if aid in ev.clip_owners:
                    oid = ev.clip_owners[aid]
                    kind_s = "Player ID" if ev.kind == "player_special" else "Team ID"
                    self.clip_tags.setdefault(aid, []).append("%s [%s %d]" % (ev.label, kind_s, oid))
                else:
                    self.clip_tags.setdefault(aid, []).append(ev.label)

    @property
    def clip_count(self):
        return max(0, len(self.toc) - 1)

    def clip_size(self, adx_id):
        ov = afs.afs2fs_file(self.game_dir, self.lang.audio_img, adx_id) if self.game_dir else None
        if ov and os.path.isfile(ov):
            return os.path.getsize(ov), True
        if 0 <= adx_id < len(self.toc):
            return self.toc[adx_id][1], False
        return 0, False

    def read_clip(self, adx_id):
        """Read raw CRI ADX bytes for `adx_id` -> (bytes, source_label)."""
        ov = afs.afs2fs_file(self.game_dir, self.lang.audio_img, adx_id) if self.game_dir else None
        if ov and os.path.isfile(ov):
            with open(ov, "rb") as f:
                return f.read(), "afs2fs (%s)" % os.path.basename(ov)
        if not self.audio_path or not os.path.isfile(self.audio_path):
            raise FileNotFoundError("%s not found in %s" % (self.lang.audio_img, os.path.join(self.game_dir, "img")))
        if not (0 < adx_id < len(self.toc)):
            raise ValueError("Clip #%d out of range (1..%d)." % (adx_id, len(self.toc) - 1))
        off, sz = self.toc[adx_id]
        if sz <= 0:
            raise ValueError("Clip #%d is empty." % adx_id)
        with open(self.audio_path, "rb") as f:
            f.seek(off)
            return f.read(sz), self.lang.audio_img


def install_clip_afs2fs(game_dir, lang, adx_id, adx_bytes):
    """Install a replacement CRI ADX clip into Kitserver afs2fs (<root>/img/dt00_<lang>.img/unnamed_<id>.adx).

    Never modifies the original dt00_<lang>.img. Keeps a timestamped .bak if overwriting an existing override.
    Returns installed path.
    """
    if not game_dir or not os.path.isdir(game_dir):
        raise ValueError("Choose your PES 2013 game folder first.")
    roots = afs.afs2fs_roots(game_dir)
    if roots:
        img_root = roots[0]
    else:
        ks = afs.kitserver_dir(game_dir)
        if not ks:
            raise ValueError("Kitserver folder not found in %s (needed for afs2fs commentary replacement)." % game_dir)
        img_root = os.path.join(ks, "example-root", "img")
    folder = os.path.join(img_root, lang.audio_img)
    os.makedirs(folder, exist_ok=True)
    # Remove/backup any existing unnamed_<id>.adx or *_<id>.adx in that folder
    dest = os.path.join(folder, "unnamed_%d.adx" % int(adx_id))
    if os.path.isfile(dest):
        bak = "%s.bak-%s" % (dest, time.strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(dest, bak)
    with open(dest, "wb") as f:
        f.write(adx_bytes)
    return dest
