# مرجع الربط: شاشات wethaq-site ↔ نقاط API

هذا الملف يربط كل شاشة/زر في `frontend/wethaq-site/js/app.js` (الموقع اللي
رفعتِه) بنقطة الـ API المقابلة لها بالباك إند. الموقع حاليًا **بيانات
تجريبية بالكامل** (مصفوفة `assets` فارغة، `angles` محلية، لا يوجد أي
`fetch`) — هذا الملف يوضّح أين يجب إضافة نداءات `fetch` لتفعيل كل شاشة.

## بيانات الدخول التجريبية (مزروعة تلقائيًا عند أول تشغيل)

| الدور | البريد | كلمة المرور |
|---|---|---|
| معاين | inspector@wethaq.sa | wethaq2026 |
| مشرف | supervisor@wethaq.sa | wethaq2026 |

## شاشة الدخول (`#login-form`)

```
POST /auth/login   { email, password }
→ { token, name, role, role_label, avatar, allowed_views }
```
خزّني `token` (مثلاً بـ `sessionStorage`) وأرسليه بكل طلب لاحق كـ
`Authorization: Bearer {token}`. استبدلي `applyRole(selectedRole)` المحلية
بتطبيق `role` و `allowed_views` القادمة من الاستجابة مباشرة.

## لوحة التحكم (`view-dashboard`)

```
GET /dashboard/stats
→ { total_assets, no_edit_approval_rate, avg_reliability, disputes_this_month }

GET /assets
→ [{ id, name, plate, odo, status, status_type, reliability, score, ... }]
```
`renderAssets()` تستبدل مصفوفة `assets` المحلية باستجابة `/assets`
مباشرة - الحقول متطابقة تقريبًا حرفيًا مع ما تتوقعه `renderAssetRow`.

## تسجيل مركبة جديدة (`view-register`)

```
POST /assets
{ asset_type, manufacturer, model, year, plate, vin,
  odometer, inspection_type, notes }
→ AssetRow ويتضمن `asset_number` الذي ينشئه الخادم تلقائيًا
```
بعد النجاح: احفظي `id` المُرجَع، ثم أنشئي جلسة معاينة:
```
POST /assets/{asset_id}/sessions   { stage: "initial" | "delivery" }
→ { session_id }
```
احفظي `session_id` (متغيّر عالمي أو `sessionStorage`) قبل الانتقال لشاشة
التصوير - كل نداءات التصوير/التحليل/المراجعة تالية تستخدمه.

## التصوير الحي الموجّه (`view-capture`)

```
GET /capture/angles
→ [{ key, label, title, sub }, ...]   ← نفس محتوى مصفوفة `angles` المحلية بالضبط
```
استبدلي مصفوفة `angles` الثابتة بهذا الاستدعاء عند تحميل الشاشة، حتى
تبقى التسميات مُدارة من مكان واحد.

عند كل التقاط (`shutter-btn`) أو رفع ملف (`handleUploadedFiles`)، بدل
`markAngleDone(idx, dataUrl)` مباشرة، أرسلي أولًا:
```
POST /sessions/{session_id}/photos
{ angle_key, image_base64, source: "camera" | "upload" }
→ { accepted, checks: [{name, passed, message_ar}], image_url }
```
لو `accepted=false`: اعرضي `checks` بدل استدعاء `markAngleDone` (نفس
فكرة `capture_upload.html` المرفق سابقًا - راجعيه كمرجع UI جاهز لعرض
هذي الحالة). لو `accepted=true`: نادي `markAngleDone(idx, image_url)`.

لعرض تقدّم الزوايا من الخادم مباشرة (بدل الحالة المحلية بالمتصفح):
```
GET /sessions/{session_id}/progress
→ { grid: [...], done_count, total, ready_for_analysis, analyzed }
```

بعد اكتمال الصور تستدعي الواجهة التحليل تلقائيًا؛ لا يُدخل الفاحص نوع الضرر:
```
POST /sessions/{session_id}/analyze
→ { damage_score, damage_grade, reliability_score, findings: [{..., repair_estimate}], formula_lines }
```

## تقرير فحص المركبة (`view-report`)

```
GET /sessions/{session_id}/report
```
الاستجابة مبنية لتطابق أقسام الشاشة حرفيًا: `asset` (ph-meta)،
`reliability_score` (الختم الدائري)، `damage_score`/`damage_grade`
(score-card الأول)، `damages` (`dmg-list`)، `photos` (`report-photos`)،
`formula` (`formula-box` - نفس نص المعادلة المعروض بالضبط)، `fingerprint`
(`fingerprint-box`)، و `qr_grid_9x9` (نفس شكل `qr-grid` الحالي لكن
مُشتقّ فعليًا من بصمة الصور، مو نمط تجريبي ثابت).

لزر "تحميل PDF" (بدل `window.print()`):
```
GET /sessions/{session_id}/report.pdf   → يفتح/يُحمَّل ملف PDF جاهز مباشرة
```
لرمز QR فعلي قابل للمسح (وليس الشبكة الزخرفية فقط):
```
GET /sessions/{session_id}/qr.png
```


## كتالوج أسعار الإصلاح (`view-pricing`) — مشرف فقط

```
GET /pricing/rules
→ { items: [{scope, manufacturer, model, year_from, year_to, part_key,
             damage_type, severity, part_cost_min, part_cost_max,
             labor_cost_min, labor_cost_max, materials_cost_min,
             materials_cost_max, source_name, source_url,
             source_checked_at, confidence_level, ...}] }

POST /pricing/rules
{ manufacturer?, model?, year_from?, year_to?, part_key, damage_type, severity?,
  action_ar, part_cost_min, part_cost_max, labor_cost_min, labor_cost_max,
  materials_cost_min, materials_cost_max, source_name?, source_url?,
  confidence_level }

PUT /pricing/rules/{rule_id}      ← تعديل قاعدة الشركة فقط
DELETE /pricing/rules/{rule_id}   ← حذف قاعدة الشركة فقط
```

قواعد السوق العامة `scope=market` للقراءة فقط من حساب الشركة. أثناء
`POST /sessions/{id}/analyze` يختار المحرك أفضل قاعدة بالترتيب: قاعدة
الشركة المطابقة ← مرجع السوق المطابق ← fallback. نتيجة كل كشف تحتوي
`repair_estimate.breakdown` و`repair_estimate.source`.

## مقارنة الحالة (`view-compare`)

```
GET /assets/{asset_id}/compare
→ { rows: [{panel_ar, initial_state_ar, delivery_state_ar, result_ar, pill_type}],
    before_image_url, after_image_url, suggested_action_ar, verdict_ar }
```
`before_image_url`/`after_image_url` تُستخدم مباشرة في `.compare-img`
بدل الأيقونتين الثابتتين. `rows` تملأ جدول "نتيجة المقارنة الآلية"
مباشرة. **يتطلب معاينة أولية ومعاينة تسليم محلَّلتين للأصل نفسه.**

## اعتماد المعاين (`view-review`)

```
GET /sessions/{session_id}/review
→ { total, reviewed, ready_for_final_approve, items: [{id, panel_ar, damage_type_ar, detail_ar, review_status}] }
```
عند اختيار "اعتماد" أو "تعديل" لكل عنصر (بدل `reviewChoice` المحلية):
```
POST /findings/{finding_id}/review   { decision: "accept" | "edit", edited_detail_ar? }
```
زر "اعتماد التقرير النهائي" (بدل `finalApprove` المحلية):
```
POST /sessions/{session_id}/approve
```
يرفض الطلب (400) إن بقي أي كشف بحالة `pending` — نفس شرط تعطيل الزر
الموجود بالواجهة أصلًا (`answered < total`).

## إدارة المستخدمين (شاشة جديدة - مشرف فقط)

الشاشة الجديدة `إدارة المستخدمين` (`view-users`) تحلّ محل الاعتماد الكامل
على الحسابات التجريبية عند الانتقال لاستخدام حقيقي مع شركة فحص:

```
POST /auth/users   { email, password, name, role, branch_id? }   ← إنشاء حساب جديد (مشرف فقط)
GET  /auth/users                                                   ← قائمة الحسابات (مشرف فقط)
PATCH /auth/users/{user_id}/status?active=false                    ← تعطيل/إعادة تفعيل الحساب
POST /auth/forgot-password  { email }                              ← بدء الاستعادة
POST /auth/reset-password   { email, reset_code, new_password }   ← تعيين كلمة مرور جديدة
POST /auth/change-password  { current_password, new_password }    ← لأي مستخدم مسجّل دخول
```

## قيود الأدوار (role-restricted) — مُحدَّثة

الصلاحيات بين **المعاين** و**المشرف** لم تعد متطابقة:

| الإجراء | معاين | مشرف |
|---|---|---|
| تسجيل مركبة / تصوير / تحليل | ✅ | ✅ |
| Feedback على نتيجة AI (صحيح/تعديل/اكتشاف خاطئ) | ✅ | ✅ |
| **الاعتماد النهائي** (`/approve`) | ❌ (403) | ✅ فقط |
| **تجاوز/إلغاء اعتماد** (`/reject`) | ❌ (403) | ✅ فقط |
| رؤية المركبات | **مركباته فقط** | **كل مركبات الشركة** |
| إدارة المستخدمين والفروع | ❌ | ✅ |

```
POST /sessions/{session_id}/reject   { reason }
```
يُستخدم من المشرف إما لرفض جلسة قبل اعتمادها، أو لتجاوز/إلغاء اعتماد
سابق (override) — يتطلب `reason` نصي إلزامي يُسجَّل في سجل تدقيق
(`approval_history`) تقدرين تجلبينه من `GET /sessions/{id}/review`.

كل هذي القيود مطبّقة فعليًا على مستوى الخادم (403 عند المخالفة)، مو
إخفاء عناصر واجهة فقط - لازم تُخفى الأزرار المقابلة بالواجهة أيضًا حسب
`allowed_views`/الدور القادم من `/auth/login` لتفادي عرض زر يفشل عند
الضغط عليه.

## المقارنة التقنية الحقيقية (مو مجرد مقارنة كشوفات مخزّنة)

`GET /assets/{asset_id}/compare` أصبحت ترجع حقلين إضافيين:

- **`technical_findings`**: لكل زاوية مصوَّرة بالجلستين (نفس الزاوية،
  وقتين مختلفين)، يقارن الخادم فعليًا فرق اللون (Delta E) وفرق
  البنية/المحاذاة (طاقة الحواف) بين صورة المعاينة الأولى ونفس الزاوية
  عند التسليم - هذا هو "الفراسة التقنية" (لون مختلف / لوح غير متطابق)
  المطلوبة، مطبّقة كمقارنة زمنية حقيقية بدل الاكتفاء بكاشف موضع الضرر
  فقط. كل عنصر فيه `angle_ar`, `damage_type_ar`, `confidence`, `region`.
- **`rows`** تتضمن الآن حقل `source`: `"stored_findings"` (من التحليل
  المخزّن) أو `"technical_diff"` (من المقارنة التقنية أعلاه) - لتمييز
  مصدر كل صف بالجدول لو حبيتي تلوّنينه بشكل مختلف بالواجهة.

## تشغيل سريع

```bash
cd wethaq
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
ثم افتحي `frontend/wethaq-site/index.html` مباشرة، وأضيفي فيه:
```js
const API_BASE = "http://localhost:8000";
```
واستبدلي نداءات البيانات التجريبية بـ `fetch` حسب الجدول أعلاه.


## Pilot v1 endpoints

- `GET /branches` — قائمة فروع الشركة.
- `POST /branches` — إنشاء فرع (مشرف).
- `PATCH /branches/{id}/status` — تفعيل/تعطيل فرع (مشرف).
- `GET /pilot/config` — خصائص الـPilot ونموذج التسعير.
- `PATCH /pilot/config` — تفعيل/تعطيل الوحدات واختيار نموذج التسعير (مشرف).
- `POST /findings/{id}/review` يدعم `accept`, `edit`, `reject` لتسجيل Feedback الفاحص على نتيجة AI.
- `GET /dashboard/stats` يعيد مؤشرات Pilot مثل جودة الصور ونسبة موافقة الفاحص على AI.
