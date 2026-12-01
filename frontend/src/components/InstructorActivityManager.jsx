import { useCallback, useEffect, useRef, useState } from 'react';
import toast from 'react-hot-toast';
import { BookOpenCheck, Plus, Save, Send, WandSparkles } from 'lucide-react';
import { courseApi } from '../api/courseApi';
import { scripts } from '../data/kana';
import { parseActivityCsv } from '../data/csvBank';
import CsvFormatGuide from './CsvFormatGuide';

const emptyItem = (type = 'quiz') => ({
  prompt: '',
  answer: '',
  options: type === 'quiz' ? 'Lựa chọn A\nLựa chọn B\nLựa chọn C\nLựa chọn D' : '',
});

const emptyForm = () => ({
  title: '',
  description: '',
  activity_type: 'quiz',
  module: '',
  session_size: 0,
  script: 'hiragana',
  characters: [],
  is_published: true,
  notify_students: true,
  items: [emptyItem()],
});

const activityLabels = {
  quiz: 'Trắc nghiệm ngắn',
  vocabulary: 'Luyện từ vựng',
  writing: 'Luyện viết ký tự',
};

export default function InstructorActivityManager({ courseId, modules }) {
  const [activities, setActivities] = useState([]);
  const [form, setForm] = useState(emptyForm);
  const [editingId, setEditingId] = useState(null);
  const [loadedCourseId, setLoadedCourseId] = useState(null);
  const [saving, setSaving] = useState(false);
  const [csvName, setCsvName] = useState('');
  const loadRequest = useRef(0);
  const csvInputRef = useRef(null);

  const fetchActivities = useCallback(
    () => courseApi.getCourseLearningActivities(courseId),
    [courseId],
  );

  const loadActivities = useCallback(async () => {
    const requestId = ++loadRequest.current;
    try {
      const data = await fetchActivities();
      if (requestId === loadRequest.current) setActivities(data);
    } catch (error) {
      if (requestId === loadRequest.current) {
        console.error('Failed to load short activities:', error);
        setActivities([]);
        toast.error(error.response?.data?.detail || 'Không thể tải bài luyện ngắn.');
      }
    } finally {
      if (requestId === loadRequest.current) setLoadedCourseId(courseId);
    }
  }, [courseId, fetchActivities]);

  useEffect(() => {
    let active = true;
    const requestId = ++loadRequest.current;
    const load = async () => {
      try {
        const data = await fetchActivities();
        if (active && requestId === loadRequest.current) setActivities(data);
      } catch (error) {
        if (active && requestId === loadRequest.current) {
          console.error('Failed to load short activities:', error);
          setActivities([]);
          toast.error(error.response?.data?.detail || 'Không thể tải bài luyện ngắn.');
        }
      } finally {
        if (active && requestId === loadRequest.current) setLoadedCourseId(courseId);
      }
    };
    load();
    return () => {
      active = false;
      loadRequest.current += 1;
    };
  }, [courseId, fetchActivities]);

  const setItem = (index, key, value) => {
    setForm((current) => ({
      ...current,
      items: current.items.map((item, itemIndex) => (
        itemIndex === index ? { ...item, [key]: value } : item
      )),
    }));
  };

  const changeType = (activityType) => {
    setForm((current) => ({
      ...current,
      activity_type: activityType,
      characters: [],
      items: activityType === 'writing' ? [] : current.items.map(() => emptyItem(activityType)),
    }));
  };

  const editActivity = (activity) => {
    setEditingId(activity.id);
    setForm({
      title: activity.title,
      description: activity.description || '',
      activity_type: activity.activity_type,
      module: activity.module || '',
      is_published: activity.is_published,
      session_size: activity.session_size || 0,
      script: (activity.items || []).some((item) => scripts.katakana.characters.includes(item.answer)) ? 'katakana' : 'hiragana',
      characters: activity.activity_type === 'writing' ? activity.items.map((item) => item.answer) : [],
      notify_students: true,
      items: activity.items.map((item) => ({
        prompt: item.prompt,
        answer: item.answer,
        options: (item.options || []).join('\n'),
      })),
    });
    document.getElementById('activity-editor')?.scrollIntoView({ behavior: 'smooth' });
  };

  const clearForm = () => {
    setEditingId(null);
    setCsvName('');
    setForm(emptyForm());
  };

  const bankCount = form.activity_type === 'writing'
    ? form.characters.length
    : form.items.filter((item) => item.prompt.trim() && item.answer.trim()).length;

  const importCsv = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    setCsvName(file.name);
    const csv = await file.text();
    if (!editingId) {
      const parsed = parseActivityCsv(csv, form.activity_type);
      if (parsed.errors.length) toast.error(parsed.errors[0]);
      if (!parsed.items.length) return;
      setForm((current) => ({ ...current, items: parsed.items }));
      toast.success(`Đã đưa ${parsed.items.length} câu vào ngân hàng. Hãy lưu hoạt động.`);
      return;
    }
    try {
      const result = await courseApi.importLearningActivityBank(editingId, csv);
      if (result.errors?.length) toast.error(result.errors[0]);
      if (result.added) toast.success(`Đã thêm ${result.added} câu vào ngân hàng.`);
      if (result.activity) editActivity(result.activity);
      await loadActivities();
    } catch (error) {
      toast.error(error.response?.data?.detail || 'Không nhập được tệp.');
    }
  };

  const saveActivity = async (event) => {
    event.preventDefault();
    const items = form.activity_type === 'writing'
      ? form.characters.map((character) => ({ prompt: 'Viết ký tự', answer: character, options: [] }))
      : form.items.map((item) => ({
        prompt: item.prompt.trim(),
        answer: item.answer.trim(),
        options: form.activity_type === 'quiz'
          ? item.options.split('\n').map((option) => option.trim()).filter(Boolean)
          : [],
      }));
    if (form.activity_type === 'writing' && items.length === 0) {
      toast.error('Hãy chọn ít nhất một ký tự trên bảng chữ.');
      return;
    }
    setSaving(true);
    try {
      const payload = {
        ...form,
        module: form.module ? Number(form.module) : null,
        session_size: Number(form.session_size) || 0,
        items,
      };
      delete payload.notify_students;
      delete payload.characters;
      delete payload.script;
      if (editingId) {
        await courseApi.updateLearningActivity(editingId, {
          ...payload,
          notify_students: form.notify_students,
        });
        toast.success('Đã cập nhật bài luyện ngắn.');
      } else {
        await courseApi.createCourseLearningActivity(courseId, payload);
        toast.success(form.is_published ? 'Đã tạo và mở bài luyện ngắn.' : 'Đã lưu bài luyện ở trạng thái nháp.');
      }
      clearForm();
      await loadActivities();
    } catch (error) {
      console.error('Failed to save short activity:', error);
      const details = error.response?.data;
      const message = details?.items?.[0] || details?.detail || 'Không thể lưu bài luyện. Hãy kiểm tra nội dung và đáp án.';
      toast.error(message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="space-y-7">
      <header className="border-b border-slate-200 pb-4">
        <p className="text-xs font-bold uppercase tracking-wider text-indigo-700">Bài học ngắn dùng chung</p>
        <h2 className="mt-1 text-xl font-semibold text-slate-950">Tạo hoạt động luyện tập</h2>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Trắc nghiệm rút từ ngân hàng. Luyện từ hỏi nghĩa sang từ hoặc từ sang nghĩa. Luyện ký tự chọn trên bảng hiragana hoặc katakana và không tự chấm nét.
        </p>
        <div className="mt-4 max-w-3xl">
          <CsvFormatGuide />
        </div>
      </header>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.3fr)_minmax(18rem,0.7fr)]">
        <form id="activity-editor" onSubmit={saveActivity} className="space-y-5 rounded-2xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between gap-3">
            <h3 className="font-semibold text-slate-900">{editingId ? 'Chỉnh sửa hoạt động' : 'Hoạt động mới'}</h3>
            {editingId && <button type="button" onClick={clearForm} className="text-xs font-semibold text-slate-600 underline">Hủy sửa</button>}
          </div>

          <label className="block text-sm font-medium text-slate-700">
            Tên hoạt động
            <input required maxLength={255} value={form.title} onChange={(event) => setForm((current) => ({ ...current, title: event.target.value }))} className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5" placeholder="Ví dụ: Ôn từ vựng Unit 1" />
          </label>

          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block text-sm font-medium text-slate-700">
              Dạng hoạt động
              <select value={form.activity_type} onChange={(event) => changeType(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5">
                {Object.entries(activityLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <label className="block text-sm font-medium text-slate-700">
              Chương (không bắt buộc)
              <select value={form.module} onChange={(event) => setForm((current) => ({ ...current, module: event.target.value }))} className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5">
                <option value="">Toàn khóa học</option>
                {modules.map((module) => <option key={module.id} value={module.id}>{module.title}</option>)}
              </select>
            </label>
          </div>

          <label className="block text-sm font-medium text-slate-700">
            Hướng dẫn
            <textarea rows={2} value={form.description} onChange={(event) => setForm((current) => ({ ...current, description: event.target.value }))} className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5" />
          </label>

          <label className="block text-sm font-medium text-slate-700">
            Số câu mỗi lượt
            <input type="number" min="0" max="50" value={form.session_size} onChange={(event) => setForm((current) => ({ ...current, session_size: event.target.value }))} className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5" />
            <span className="mt-1 block text-xs font-normal text-slate-500">0 nghĩa là dùng cả ngân hàng. Câu chưa gặp được rút trước, sau đó đến câu làm lâu nhất.</span>
          </label>

          {form.activity_type !== 'writing' && (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="text-sm font-semibold text-slate-900">Ngân hàng đang có {bankCount} câu</p>
                <button
                  type="button"
                  onClick={() => csvInputRef.current?.click()}
                  className="rounded-lg bg-indigo-700 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-800"
                >
                  Chọn tệp CSV
                </button>
                <input
                  ref={csvInputRef}
                  type="file"
                  accept=".csv,text/csv"
                  className="sr-only"
                  onChange={importCsv}
                />
              </div>
              <p className="mt-2 text-xs text-slate-600">
                {csvName ? `Đã chọn ${csvName}. ` : ''}
                Có thể nhập nghĩa và từ bằng tay bên dưới, hoặc chọn tệp để thêm cả ngân hàng.
                {editingId ? ' Tệp được thêm vào hoạt động đang sửa.' : ' Với hoạt động mới, hãy lưu sau khi tệp đã vào danh sách.'}
              </p>
            </div>
          )}

          <div className="space-y-4">
            {form.activity_type === 'writing' ? (
              <fieldset className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
                <legend className="text-sm font-semibold text-slate-800">Bảng chữ</legend>
                <div className="flex gap-2">
                  {Object.entries(scripts).map(([key, script]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => setForm((current) => ({ ...current, script: key, characters: [] }))}
                      className={`rounded-lg border px-3 py-1.5 text-sm font-semibold ${form.script === key ? 'border-indigo-600 bg-indigo-50 text-indigo-800' : 'border-slate-300 text-slate-700'}`}
                    >
                      {script.label}
                    </button>
                  ))}
                </div>
                <div className="grid grid-cols-5 gap-2 sm:grid-cols-10">
                  {scripts[form.script].characters.map((character) => {
                    const selected = form.characters.includes(character);
                    return (
                      <button
                        key={character}
                        type="button"
                        onClick={() => setForm((current) => ({
                          ...current,
                          characters: selected
                            ? current.characters.filter((item) => item !== character)
                            : [...current.characters, character],
                        }))}
                        className={`rounded-lg border py-2 text-lg ${selected ? 'border-indigo-600 bg-indigo-700 text-white' : 'border-slate-300 bg-white text-slate-900'}`}
                      >
                        {character}
                      </button>
                    );
                  })}
                </div>
                <p className="text-xs text-slate-500">Đã chọn {form.characters.length} ký tự. Học viên vẽ các chữ này; hệ thống không tự chấm nét.</p>
              </fieldset>
            ) : form.items.map((item, index) => (
              <fieldset key={index} className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
                <div className="flex items-center justify-between">
                  <legend className="text-sm font-semibold text-slate-800">Nội dung {index + 1}</legend>
                  {form.items.length > 1 && <button type="button" onClick={() => setForm((current) => ({ ...current, items: current.items.filter((_, itemIndex) => itemIndex !== index) }))} className="text-xs font-semibold text-rose-700">Xóa</button>}
                </div>
                <label className="block text-sm text-slate-700">
                  {form.activity_type === 'vocabulary' ? 'Nghĩa' : 'Câu hỏi / gợi ý'}
                  <input required value={item.prompt} onChange={(event) => setItem(index, 'prompt', event.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2" placeholder={form.activity_type === 'vocabulary' ? 'Nghĩa học viên nhìn thấy' : 'Nhập câu hỏi'} />
                </label>
                <label className="block text-sm text-slate-700">
                  {form.activity_type === 'vocabulary' ? 'Từ' : 'Đáp án'}
                  <input required value={item.answer} onChange={(event) => setItem(index, 'answer', event.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2" placeholder={form.activity_type === 'vocabulary' ? 'Từ cần nhớ' : 'Đáp án đúng'} />
                </label>
                {form.activity_type === 'quiz' && (
                  <>
                    <label className="block text-sm text-slate-700">
                      Các lựa chọn (mỗi dòng một lựa chọn)
                      <textarea required rows={4} value={item.options} onChange={(event) => setItem(index, 'options', event.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2" />
                    </label>
                    <p className="text-xs text-slate-500">Đáp án phải khớp chính xác một dòng lựa chọn.</p>
                  </>
                )}
              </fieldset>
            ))}
            {form.activity_type !== 'writing' && (
              <button type="button" onClick={() => setForm((current) => ({ ...current, items: [...current.items, emptyItem(current.activity_type)] }))} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">
                <Plus className="h-4 w-4" /> Thêm nội dung
              </button>
            )}
          </div>

          <div className="flex flex-wrap gap-5 border-t border-slate-200 pt-4">
            <label className="inline-flex items-center gap-2 text-sm text-slate-700">
              <input type="checkbox" checked={form.is_published} onChange={(event) => setForm((current) => ({ ...current, is_published: event.target.checked }))} />
              {form.is_published ? 'Mở cho học viên' : 'Lưu ở trạng thái nháp'}
            </label>
            <label className="inline-flex items-center gap-2 text-sm text-slate-700">
              <input type="checkbox" checked={form.notify_students} onChange={(event) => setForm((current) => ({ ...current, notify_students: event.target.checked }))} />
              Gửi thông báo khi mở hoặc cập nhật
            </label>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={saving} className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-indigo-700 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-800 disabled:opacity-50">
              {editingId ? <Save className="h-4 w-4" /> : <Send className="h-4 w-4" />}
              {saving ? 'Đang lưu…' : editingId ? 'Lưu thay đổi' : 'Tạo hoạt động'}
            </button>
            {editingId && <button type="button" onClick={clearForm} className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700">Hủy</button>}
          </div>
        </form>

        <aside className="space-y-4">
          <div className="rounded-2xl border border-indigo-100 bg-indigo-50 p-4">
            <div className="flex items-center gap-2 font-semibold text-indigo-950"><WandSparkles className="h-4 w-4" /> Dùng cho nhiều môn</div>
            <ul className="mt-3 list-disc space-y-2 pl-5 text-sm text-indigo-950/80">
              <li>Ngôn ngữ: luyện nhận diện và gõ từ vựng.</li>
              <li>Chữ phi Latin: xem ký tự mẫu rồi luyện viết trên bảng vẽ.</li>
              <li>Lập trình, triết học và môn khác: tạo quiz ngắn nhiều lựa chọn.</li>
            </ul>
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white p-4">
            <div className="flex items-center gap-2 font-semibold text-slate-900"><BookOpenCheck className="h-4 w-4" /> Hoạt động trong khóa học</div>
            {loadedCourseId !== courseId ? <p className="mt-3 text-sm text-slate-500">Đang tải…</p> : activities.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">Chưa có hoạt động nào.</p>
            ) : (
              <ul className="mt-3 divide-y divide-slate-100">
                {activities.map((activity) => (
                  <li key={activity.id} className="flex items-start justify-between gap-3 py-3">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-slate-800">{activity.title}</p>
                      <p className="mt-1 text-xs text-slate-500">{activityLabels[activity.activity_type]} · {activity.items?.length || 0} câu · {activity.is_published ? 'Đang mở' : 'Bản nháp'}</p>
                    </div>
                    <button type="button" onClick={() => editActivity(activity)} className="shrink-0 rounded-md border border-slate-300 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">Sửa</button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </aside>
      </div>
    </section>
  );
}
