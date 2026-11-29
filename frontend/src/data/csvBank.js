const cell = (raw, name) => {
  const found = Object.entries(raw).find(([key]) => (key || '').trim().toLowerCase() === name);
  return found ? String(found[1] ?? '').trim() : '';
};

const parseCsv = (text) => {
  const rows = [];
  let current = '';
  let row = [];
  let quoted = false;
  const source = text.replace(/^\uFEFF/, '');
  for (let index = 0; index < source.length; index += 1) {
    const character = source[index];
    if (quoted) {
      if (character === '"') {
        if (source[index + 1] === '"') {
          current += '"';
          index += 1;
        } else {
          quoted = false;
        }
      } else {
        current += character;
      }
      continue;
    }
    if (character === '"') {
      quoted = true;
    } else if (character === ',') {
      row.push(current);
      current = '';
    } else if (character === '\n') {
      row.push(current);
      rows.push(row);
      row = [];
      current = '';
    } else if (character !== '\r') {
      current += character;
    }
  }
  if (current || row.length) {
    row.push(current);
    rows.push(row);
  }
  const [header, ...body] = rows.filter((line) => line.some((value) => value.trim()));
  if (!header) return { fields: [], records: [] };
  const fields = header.map((name) => name.trim().toLowerCase());
  const records = body.map((values) => Object.fromEntries(fields.map((name, index) => [name, values[index] ?? ''])));
  return { fields, records };
};

export const parseActivityCsv = (text, activityType) => {
  const { fields, records } = parseCsv(text);
  if (!records.length && !fields.length) return { items: [], errors: ['Tệp không có nội dung.'] };
  if (!['prompt', 'answer', 'options'].every((name) => fields.includes(name))) {
    return { items: [], errors: ['Tệp cần đủ cột prompt, answer và options.'] };
  }
  const items = [];
  const errors = [];
  records.forEach((raw, index) => {
    const prompt = cell(raw, 'prompt');
    const answer = cell(raw, 'answer');
    const options = cell(raw, 'options').split('|').map((part) => part.trim()).filter(Boolean);
    const line = index + 2;
    if (!prompt || !answer) {
      errors.push(`Dòng ${line}: thiếu prompt hoặc answer.`);
      return;
    }
    if (activityType === 'quiz') {
      if (options.length < 2 || !options.includes(answer)) {
        errors.push(`Dòng ${line}: cần ít nhất hai lựa chọn và đáp án phải nằm trong đó.`);
        return;
      }
    } else if (options.length) {
      errors.push(`Dòng ${line}: luyện từ không dùng cột options.`);
      return;
    }
    items.push({
      prompt,
      answer,
      options: activityType === 'quiz' ? options.join('\n') : '',
    });
  });
  return { items, errors };
};
