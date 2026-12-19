import json
import os
import threading
from dataclasses import dataclass, asdict, fields as dataclass_fields
from typing import Optional
from core.logger import APP_DIR, get_logger

_LOG = get_logger('KickDropMiner.drops')


def _safe_float(val, default: float = 0.0) -> float:
    if val is None:
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _safe_str(val, default: str = '') -> str:
    if val is None:
        return default
    return str(val)


@dataclass
class Drop:
    id: int
    campaign_id: int
    campaign_name: str
    reward_name: str
    required_minutes: float
    watched_minutes: float
    claimed: bool
    drop_type: int          # 1 = specific streamers, 2 = any in category
    usernames: list
    category_id: int
    priority: int
    enabled: bool = True

    @property
    def remaining_minutes(self) -> float:
        req = _safe_float(self.required_minutes)
        wat = _safe_float(self.watched_minutes)
        return max(0.0, req - wat)

    @property
    def progress_pct(self) -> float:
        req = _safe_float(self.required_minutes)
        wat = _safe_float(self.watched_minutes)
        if req <= 0:
            return 100.0
        return min(100.0, max(0.0, (wat / req) * 100.0))

    @property
    def status(self) -> str:
        if self.claimed:
            return 'Claimed'
        if self.remaining_minutes <= 0:
            return 'Ready'
        return 'Pending'


class DropManager:
    def __init__(self, save_path: str | None = None):
        self.save_path = save_path or os.path.join(APP_DIR, 'drops_state.json')
        self.drops: list[Drop] = []
        self._lock = threading.RLock()

    # ------------------------------------------------------------------
    # Thread-safe snapshot
    # ------------------------------------------------------------------

    def snapshot(self) -> list[Drop]:
        with self._lock:
            return list(self.drops)

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def load_from_api(self, campaigns_data: dict):
        """Parse API response into Drop objects, preserving existing progress/priority."""
        if not isinstance(campaigns_data, dict):
            _LOG.warning('load_from_api received non-dict payload: %s', type(campaigns_data).__name__)
            return

        raw_campaigns = campaigns_data.get('data')
        if not isinstance(raw_campaigns, list):
            _LOG.warning('load_from_api missing list in data field: %r', type(raw_campaigns).__name__)
            return

        with self._lock:
            existing = {d.id: d for d in self.drops}
            new_drops: list[Drop] = []
            auto_priority = 0

            for campaign in raw_campaigns:
                if not isinstance(campaign, dict):
                    continue
                if campaign.get('status') == 'expired':
                    continue

                campaign_id = campaign.get('id')
                campaign_name = _safe_str(campaign.get('name'), 'Unknown Campaign')
                category = campaign.get('category') or {}
                category_id = category.get('id') if isinstance(category, dict) else None
                if category_id is None:
                    continue

                channels = campaign.get('channels') or []
                rewards = campaign.get('rewards') or []
                if not isinstance(channels, list):
                    channels = []
                if not isinstance(rewards, list):
                    rewards = []

                if not channels:
                    # Type 2: any streamer in the category, one entry per reward
                    for reward in rewards:
                        if not isinstance(reward, dict):
                            continue
                        rid = reward.get('id')
                        if rid is None:
                            continue
                        if rid in existing:
                            d = existing[rid]
                            d.campaign_name = campaign_name
                            d.reward_name = _safe_str(reward.get('name'), d.reward_name)
                            req = _safe_float(reward.get('required_units'), d.required_minutes)
                            if req > 0:
                                d.required_minutes = req
                            new_drops.append(d)
                        else:
                            new_drops.append(Drop(
                                id=rid,
                                campaign_id=campaign_id,
                                campaign_name=campaign_name,
                                reward_name=_safe_str(reward.get('name'), 'Unknown Reward'),
                                required_minutes=_safe_float(reward.get('required_units'), 0.0),
                                watched_minutes=0.0,
                                claimed=bool(reward.get('claimed', False)),
                                drop_type=2,
                                usernames=[],
                                category_id=category_id,
                                priority=auto_priority,
                            ))
                        auto_priority += 1
                else:
                    # Type 1: specific streamers
                    usernames = [
                        ch.get('slug') for ch in channels
                        if isinstance(ch, dict) and ch.get('slug')
                    ]
                    valid_rewards = [r for r in rewards if isinstance(r, dict)]
                    total_minutes = sum(_safe_float(r.get('required_units'), 0.0) for r in valid_rewards)
                    rid = valid_rewards[0].get('id') if valid_rewards else None
                    if rid is None:
                        continue
                    if rid in existing:
                        d = existing[rid]
                        d.campaign_name = campaign_name
                        d.usernames = usernames
                        d.required_minutes = total_minutes
                        new_drops.append(d)
                    else:
                        new_drops.append(Drop(
                            id=rid,
                            campaign_id=campaign_id,
                            campaign_name=campaign_name,
                            reward_name=_safe_str(valid_rewards[0].get('name'), 'Unknown') if valid_rewards else 'Unknown',
                            required_minutes=total_minutes,
                            watched_minutes=0.0,
                            claimed=False,
                            drop_type=1,
                            usernames=usernames,
                            category_id=category_id,
                            priority=auto_priority,
                        ))
                    auto_priority += 1

            self.drops = new_drops
            self._sort()
            self.save()

    def sync_progress(self, progress_data: dict):
        """Update claimed/watch progress from the /drops/progress API response."""
        if not isinstance(progress_data, dict):
            return
        raw_campaigns = progress_data.get('data')
        if not isinstance(raw_campaigns, list):
            return

        reward_map: dict[int, dict] = {}
        for campaign in raw_campaigns:
            if not isinstance(campaign, dict):
                continue
            for reward in (campaign.get('rewards') or []):
                if not isinstance(reward, dict):
                    continue
                rid = reward.get('id')
                if rid is not None:
                    reward_map[rid] = {
                        'claimed': bool(reward.get('claimed', False)),
                        'progress': _safe_float(reward.get('progress'), 0.0),
                    }

        with self._lock:
            for drop in self.drops:
                if drop.id in reward_map:
                    info = reward_map[drop.id]
                    drop.claimed = info['claimed']
                    if info['progress'] > 0:
                        drop.watched_minutes = drop.required_minutes * info['progress']
            self.save()

    # ------------------------------------------------------------------
    # State mutations
    # ------------------------------------------------------------------

    def update_progress(self, drop_id: int, seconds: int):
        with self._lock:
            for drop in self.drops:
                if drop.id == drop_id:
                    drop.watched_minutes = min(
                        drop.required_minutes,
                        drop.watched_minutes + seconds / 60.0,
                    )
                    self.save()
                    return

    def mark_claimed(self, drop_id: int):
        with self._lock:
            for drop in self.drops:
                if drop.id == drop_id:
                    drop.claimed = True
                    drop.watched_minutes = drop.required_minutes
                    self.save()
                    return

    def toggle_enabled(self, drop_id: int):
        with self._lock:
            for drop in self.drops:
                if drop.id == drop_id:
                    drop.enabled = not drop.enabled
                    self.save()
                    return

    def move_up(self, drop_id: int):
        with self._lock:
            idx = self._index_of(drop_id)
            if idx > 0:
                self.drops[idx].priority, self.drops[idx - 1].priority = (
                    self.drops[idx - 1].priority,
                    self.drops[idx].priority,
                )
                self._sort()
                self.save()

    def move_down(self, drop_id: int):
        with self._lock:
            idx = self._index_of(drop_id)
            if idx != -1 and idx < len(self.drops) - 1:
                self.drops[idx].priority, self.drops[idx + 1].priority = (
                    self.drops[idx + 1].priority,
                    self.drops[idx].priority,
                )
                self._sort()
                self.save()

    def set_priority(self, drop_id: int, new_position: int):
        """Move drop to new_position (1-based)."""
        with self._lock:
            idx = self._index_of(drop_id)
            if idx == -1:
                return
            drop = self.drops.pop(idx)
            insert_at = max(0, min(new_position - 1, len(self.drops)))
            self.drops.insert(insert_at, drop)
            self._renumber()
            self.save()

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def get_next_pending(self) -> Optional[Drop]:
        with self._lock:
            for drop in self.drops:
                if drop.enabled and not drop.claimed and drop.remaining_minutes > 0:
                    return drop
            return None

    def get_claimable(self) -> list[Drop]:
        with self._lock:
            return [d for d in self.drops if not d.claimed and d.remaining_minutes <= 0]

    def _index_of(self, drop_id: int) -> int:
        with self._lock:
            for i, d in enumerate(self.drops):
                if d.id == drop_id:
                    return i
            return -1

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save(self):
        with self._lock:
            tmp_path = self.save_path + '.tmp'
            try:
                with open(tmp_path, 'w', encoding='utf-8') as f:
                    json.dump([asdict(d) for d in self.drops], f, indent=2)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, self.save_path)
            except Exception as exc:
                _LOG.error('Failed to save drops_state.json: %s', exc)

    def load(self) -> bool:
        with self._lock:
            if not os.path.exists(self.save_path):
                return False
            try:
                with open(self.save_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                if not isinstance(data, list):
                    _LOG.warning('drops_state.json root is not a list')
                    return False
                valid_keys = {f.name for f in dataclass_fields(Drop)}
                loaded: list[Drop] = []
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    filtered = {k: v for k, v in item.items() if k in valid_keys}
                    filtered['campaign_name'] = _safe_str(filtered.get('campaign_name'), 'Unknown Campaign')
                    filtered['reward_name'] = _safe_str(filtered.get('reward_name'), 'Unknown Reward')
                    filtered['required_minutes'] = _safe_float(filtered.get('required_minutes'), 0.0)
                    filtered['watched_minutes'] = _safe_float(filtered.get('watched_minutes'), 0.0)
                    filtered['usernames'] = filtered.get('usernames') if isinstance(filtered.get('usernames'), list) else []
                    loaded.append(Drop(**filtered))
                self.drops = loaded
                _LOG.info('Loaded %d drop(s) from drops_state.json', len(self.drops))
                return True
            except Exception as exc:
                _LOG.error('Failed to load drops_state.json: %s', exc)
                return False

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _sort(self):
        self.drops.sort(key=lambda d: d.priority)

    def _renumber(self):
        for i, d in enumerate(self.drops):
            d.priority = i
