"""
PDF 简历/CV 写入器（WeasyPrint + Jinja2）
Resume 模式：蓝色主题，bullet points
CV 模式：绿色主题，叙事段落
"""
from __future__ import annotations

from jinja2 import Template

TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  @page { margin: 1.6cm 2cm; size: A4; }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: "Helvetica Neue", Arial, sans-serif;
         font-size: 10pt; color: #1f2937; line-height: 1.55; }

  {% if mode == 'cv' %}
  :root { --accent: #0f6e56; --accent-light: #e1f5ee; }
  {% else %}
  :root { --accent: #1e40af; --accent-light: #eff6ff; }
  {% endif %}

  h1 { font-size: 22pt; color: var(--accent); text-align: center; margin-bottom: 2px; }
  .cv-subtitle { text-align: center; color: #6b7280; font-style: italic;
                 font-size: 9pt; margin-bottom: 4px; }
  .contact { text-align: center; color: #6b7280; font-size: 9pt; margin-bottom: 12px; }

  .section-title {
    font-size: 9pt; font-weight: bold; color: var(--accent);
    text-transform: uppercase; letter-spacing: 0.08em;
    border-bottom: 1.5px solid var(--accent);
    margin: 14px 0 6px; padding-bottom: 3px;
  }
  p, .summary { font-size: 10pt; color: #374151; margin-bottom: 6px; }

  .job-header { display: flex; justify-content: space-between;
                align-items: baseline; margin-top: 9px; }
  .job-title  { font-size: 11pt; font-weight: bold; }
  .job-period { font-size: 9pt; color: #6b7280; }
  .job-sub    { font-size: 10pt; color: #6b7280; font-style: italic; margin: 1px 0 3px; }

  /* Resume: bullets */
  ul { padding-left: 16px; margin: 2px 0 6px; }
  li { font-size: 10pt; margin-bottom: 2px; }

  /* CV: narrative paragraph */
  .narrative { font-size: 10pt; color: #374151; margin: 3px 0 8px; line-height: 1.6; }

  .edu-row { display: flex; justify-content: space-between;
             align-items: baseline; margin-top: 5px; }
  .edu-name { font-size: 10pt; font-weight: bold; }
  .edu-year { font-size: 9pt; color: #6b7280; }

  .skills-line { font-size: 10pt; color: #374151; }

  .ai-box {
    background: var(--accent-light); border-left: 3px solid var(--accent);
    padding: 8px 12px; margin-top: 4px; border-radius: 0 4px 4px 0;
    font-size: 10pt; color: #374151;
  }
  .ai-github { color: var(--accent); font-size: 9.5pt; margin-top: 4px; }

  {% if mode == 'cv' %}
  .personal-box {
    background: var(--accent-light); border-left: 3px solid var(--accent);
    padding: 8px 12px; margin-top: 4px; border-radius: 0 4px 4px 0;
    font-size: 10pt; color: #374151;
  }
  .cl-box {
    background: #fafafa; border: 1px solid #e5e7eb;
    padding: 10px 14px; border-radius: 4px; margin-top: 4px;
    font-size: 10pt; color: #374151; font-style: italic;
  }
  {% endif %}
</style>
</head>
<body>

<h1>{{ basic.name }}</h1>
{% if mode == 'cv' %}<div class="cv-subtitle">Curriculum Vitae</div>{% endif %}

<div class="contact">
  {% set contacts = [] %}
  {% if basic.email %}{% set _ = contacts.append(basic.email) %}{% endif %}
  {% if basic.phone %}{% set _ = contacts.append(basic.phone) %}{% endif %}
  {% if basic.location %}{% set _ = contacts.append(basic.location) %}{% endif %}
  {% if basic.linkedin %}{% set _ = contacts.append(basic.linkedin) %}{% endif %}
  {{ contacts | join('  |  ') }}
</div>

{% if summary %}
<div class="section-title">{% if mode == 'cv' %}Professional Summary{% else %}Summary{% endif %}</div>
<p class="summary">{{ summary }}</p>
{% endif %}

{% if mode == 'cv' and cover_letter_opening %}
<div class="section-title">Why This Role</div>
<div class="cl-box">{{ cover_letter_opening }}</div>
{% endif %}

{% if work_experience %}
<div class="section-title">Professional Experience</div>
{% for job in work_experience %}
<div class="job-header">
  <span class="job-title">{{ job.title }}</span>
  <span class="job-period">{{ job.start }} – {{ job.end }}</span>
</div>
<div class="job-sub">{{ job.company }}  ·  {{ job.location }}</div>
{% if mode == 'cv' %}
  <p class="narrative">{{ job.narrative }}</p>
{% else %}
  <ul>{% for b in job.bullets %}<li>{{ b }}</li>{% endfor %}</ul>
{% endif %}
{% endfor %}
{% endif %}

{% if education %}
<div class="section-title">Education</div>
{% for edu in education %}
<div class="edu-row">
  <span class="edu-name">{{ edu.school }}  —  {{ edu.degree }}, {{ edu.major }}</span>
  <span class="edu-year">{{ edu.graduation }}</span>
</div>
{% endfor %}
{% endif %}

{% if credentials %}
<div class="section-title">Credentials</div>
<ul>{% for c in credentials %}<li>{{ c }}</li>{% endfor %}</ul>
{% endif %}

{% if skills.highlight %}
<div class="section-title">Core Skills</div>
<div class="skills-line">{{ skills.highlight | join('  ·  ') }}</div>
{% endif %}

{% if ai_section %}
<div class="section-title">AI Projects &amp; Tech</div>
<div class="ai-box">
  {% if 'GitHub:' in ai_section %}
    {% set parts = ai_section.split('GitHub:', 1) %}
    <p>{{ parts[0].strip() }}</p>
    <p class="ai-github">GitHub: {{ parts[1].strip() }}</p>
  {% else %}
    <p>{{ ai_section }}</p>
  {% endif %}
</div>
{% endif %}

{% if mode == 'cv' and personal_section %}
<div class="section-title">Beyond the Resume</div>
<div class="personal-box">{{ personal_section }}</div>
{% endif %}

</body>
</html>
"""


def write(data: dict, output_path: str) -> None:
    from weasyprint import HTML
    html = Template(TEMPLATE).render(**data)
    HTML(string=html).write_pdf(output_path)
