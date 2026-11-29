"""Short-activity banks: CSV import and one drawn session."""

import csv
import io
import random

from lms_core.models import LearningActivity, LearningActivityAttempt, LearningActivityItem


def parse_bank_csv(text, activity_type):
    """Return (rows, errors). A row is prompt, answer, options."""
    if not str(text or '').strip():
        return [], ['Tệp không có nội dung.']
    sample = text.lstrip('\ufeff')
    reader = csv.DictReader(io.StringIO(sample))
    fields = {(name or '').strip().lower() for name in (reader.fieldnames or [])}
    required = {'prompt', 'answer', 'options'}
    if not required <= fields:
        return [], ['Tệp cần đủ cột prompt, answer và options.']

    def cell(raw, name):
        for key, value in raw.items():
            if (key or '').strip().lower() == name:
                return '' if value is None else str(value)
        return ''

    rows = []
    errors = []
    for index, raw in enumerate(reader, start=2):
        if raw is None:
            continue
        prompt = cell(raw, 'prompt').strip()
        answer = cell(raw, 'answer').strip()
        options_cell = cell(raw, 'options').strip()
        options = [part.strip() for part in options_cell.split('|') if part.strip()]
        if not prompt or not answer:
            errors.append(f'Dòng {index}: thiếu prompt hoặc answer.')
            continue
        if activity_type == LearningActivity.QUIZ:
            if len(options) < 2:
                errors.append(f'Dòng {index}: trắc nghiệm cần ít nhất hai lựa chọn, cách nhau bởi |.')
                continue
            if answer not in options:
                errors.append(f'Dòng {index}: đáp án phải nằm trong các lựa chọn.')
                continue
        elif activity_type == LearningActivity.VOCABULARY:
            if options:
                errors.append(f'Dòng {index}: luyện từ không dùng cột options.')
                continue
            options = []
        elif activity_type == LearningActivity.WRITING:
            errors.append(f'Dòng {index}: luyện ký tự chọn trên bảng chữ, không nhập từ tệp.')
            continue
        rows.append({'prompt': prompt, 'answer': answer, 'options': options})
    return rows, errors


def parse_practice_csv(text):
    """Rows for the practice bank: word, meaning, and optional romaji."""
    if not str(text or '').strip():
        return [], ['Tệp không có nội dung.']
    sample = text.lstrip('\ufeff')
    reader = csv.DictReader(io.StringIO(sample))
    fields = {(name or '').strip().lower() for name in (reader.fieldnames or [])}
    if not {'word', 'meaning'} <= fields:
        return [], ['Tệp luyện từ cần đủ cột word và meaning. Cột romaji là tùy chọn.']

    def cell(raw, name):
        for key, value in raw.items():
            if (key or '').strip().lower() == name:
                return '' if value is None else str(value)
        return ''

    rows = []
    errors = []
    for index, raw in enumerate(reader, start=2):
        if raw is None:
            continue
        word = cell(raw, 'word').strip()
        meaning = cell(raw, 'meaning').strip()
        romaji = cell(raw, 'romaji').strip()
        if not word or not meaning:
            errors.append(f'Dòng {index}: thiếu word hoặc meaning.')
            continue
        rows.append({'word': word, 'meaning': meaning, 'romaji': romaji})
    return rows, errors


def import_bank_rows(activity, rows):
    existing = activity.items.count()
    accepted = rows[: max(0, 50 - existing)]
    rejected = len(rows) - len(accepted)
    created = []
    order = existing
    for row in accepted:
        order += 1
        created.append(LearningActivityItem.objects.create(
            activity=activity,
            prompt=row['prompt'],
            answer=row['answer'],
            options=row['options'],
            order=order,
        ))
    return created, rejected


def _seen_last(activity, student):
    last = {}
    attempts = LearningActivityAttempt.objects.filter(
        activity=activity, student=student, submitted=True,
    )
    for attempt in attempts:
        item_ids = [row.get('item_id') for row in (attempt.responses or [])]
        if not item_ids:
            item_ids = [row.get('item_id') for row in (attempt.drawn or [])]
        for item_id in item_ids:
            if item_id is None:
                continue
            current = last.get(item_id)
            if current is None or attempt.submitted_at > current:
                last[item_id] = attempt.submitted_at
    return last


def draw_session(activity, student):
    items = list(activity.items.all())
    if not items:
        return []
    size = activity.session_size or len(items)
    size = max(1, min(size, len(items)))
    seen = _seen_last(activity, student)
    unseen = [item for item in items if item.id not in seen]
    known = [item for item in items if item.id in seen]
    unseen.sort(key=lambda item: item.id)
    random.shuffle(unseen)
    known.sort(key=lambda item: (seen[item.id], item.id))
    picked = (unseen + known)[:size]
    drawn = []
    for item in picked:
        direction = None
        if activity.activity_type == LearningActivity.VOCABULARY:
            direction = random.choice(('meaning_to_word', 'word_to_meaning'))
            stimulus = item.prompt if direction == 'meaning_to_word' else item.answer
        elif activity.activity_type == LearningActivity.WRITING:
            stimulus = item.answer
        else:
            stimulus = item.prompt
        drawn.append({
            'item_id': item.id,
            'direction': direction,
            'stimulus': stimulus,
            'options': list(item.options or []) if activity.activity_type == LearningActivity.QUIZ else [],
        })
    return drawn
