import uuid

from django.db import models


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True, verbose_name='分类名称')
    description = models.TextField(blank=True, verbose_name='描述')
    color = models.CharField(max_length=20, default='#0d9488', verbose_name='颜色')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '知识分类'
        verbose_name_plural = verbose_name
        ordering = ['name']

    def __str__(self):
        return self.name


class Tag(models.Model):
    name = models.CharField(max_length=50, unique=True, verbose_name='标签')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '标签'
        verbose_name_plural = verbose_name
        ordering = ['name']

    def __str__(self):
        return self.name


class Folder(models.Model):
    name = models.CharField(max_length=255, verbose_name='文件夹名称')
    parent = models.ForeignKey(
        'self', on_delete=models.CASCADE, null=True, blank=True, related_name='children'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '文件夹'
        verbose_name_plural = verbose_name
        ordering = ['name']
        unique_together = [['parent', 'name']]

    def __str__(self):
        return self.name

    @property
    def path(self) -> str:
        parts = [self.name]
        node = self.parent
        while node:
            parts.insert(0, node.name)
            node = node.parent
        return '/'.join(parts)


class Document(models.Model):
    STATUS_CHOICES = [
        ('pending', '待解析'),
        ('processing', '解析中'),
        ('ready', '已就绪'),
        ('failed', '解析失败'),
    ]
    SOURCE_CHOICES = [
        ('upload', '本地上传'),
        ('manual', '在线编辑'),
        ('import', '批量导入'),
    ]

    title = models.CharField(max_length=255, verbose_name='标题')
    folder = models.ForeignKey(
        Folder, on_delete=models.CASCADE, null=True, blank=True, related_name='documents'
    )
    markdown_content = models.TextField(blank=True, verbose_name='Markdown 内容')
    file = models.FileField(upload_to='documents/', blank=True, null=True, verbose_name='文件')
    file_type = models.CharField(max_length=20, blank=True, verbose_name='文件类型')
    file_size = models.PositiveIntegerField(default=0, verbose_name='文件大小')
    raw_content = models.TextField(blank=True, verbose_name='原始文本')
    summary = models.TextField(blank=True, verbose_name='摘要')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default='manual')
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True, related_name='documents'
    )
    tags = models.ManyToManyField(Tag, blank=True, related_name='documents')
    chunk_count = models.PositiveIntegerField(default=0)
    parse_error = models.TextField(blank=True)
    optimize_cache = models.JSONField(default=dict, blank=True, verbose_name='优化诊断缓存')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '文档'
        verbose_name_plural = verbose_name
        ordering = ['title']

    def __str__(self):
        return self.title


class DocumentChunk(models.Model):
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name='chunks')
    chunk_index = models.PositiveIntegerField(default=0)
    content = models.TextField(verbose_name='分块内容')
    token_count = models.PositiveIntegerField(default=0)
    page_start = models.PositiveIntegerField(null=True, blank=True)
    page_end = models.PositiveIntegerField(null=True, blank=True)
    es_id = models.CharField(max_length=100, blank=True, verbose_name='ES文档ID')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '文档分块'
        verbose_name_plural = verbose_name
        ordering = ['document', 'chunk_index']
        unique_together = [['document', 'chunk_index']]

    def __str__(self):
        return f'{self.document.title} #{self.chunk_index}'


class KnowledgeLink(models.Model):
    LINK_TYPES = [
        ('prerequisite', '前置知识'),
        ('application', '应用延伸'),
        ('contrast', '对比辨析'),
        ('extension', '概念扩展'),
        ('related', '主题相关'),
        ('reference', '引用'),
        ('similar', '相似'),
        ('parent', '上级'),
    ]

    source = models.ForeignKey(Document, on_delete=models.CASCADE, related_name='outgoing_links')
    target = models.ForeignKey(Document, on_delete=models.CASCADE, related_name='incoming_links')
    link_type = models.CharField(max_length=20, choices=LINK_TYPES, default='related')
    strength = models.FloatField(default=0.5, verbose_name='关联强度')
    reason = models.CharField(max_length=255, blank=True, verbose_name='关联原因')
    bridge_concept = models.CharField(max_length=100, blank=True, verbose_name='桥梁概念')
    explanation = models.TextField(blank=True, verbose_name='联系说明')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '知识关联'
        verbose_name_plural = verbose_name
        unique_together = [['source', 'target', 'link_type']]


class ConceptCard(models.Model):
    """从文档抽取的可记忆知识点卡片。"""
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name='concept_cards')
    concept = models.CharField(max_length=120, verbose_name='核心概念')
    front = models.TextField(verbose_name='问题/提示')
    back = models.TextField(verbose_name='答案/要点')
    difficulty = models.PositiveSmallIntegerField(default=3, verbose_name='难度')
    provenance = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '概念卡片'
        verbose_name_plural = verbose_name
        ordering = ['document', 'id']

    def __str__(self):
        return f'{self.concept} ({self.document.title})'


class MemoryReview(models.Model):
    """间隔重复记忆状态（SM-2）。"""
    RATING_CHOICES = [
        ('again', '重来'),
        ('hard', '困难'),
        ('good', '良好'),
        ('easy', '简单'),
    ]

    card = models.OneToOneField(ConceptCard, on_delete=models.CASCADE, related_name='review')
    mastery = models.FloatField(default=0, verbose_name='掌握度')
    ease_factor = models.FloatField(default=2.5)
    interval_days = models.PositiveIntegerField(default=0)
    repetitions = models.PositiveIntegerField(default=0)
    next_review_at = models.DateTimeField(verbose_name='下次复习')
    last_review_at = models.DateTimeField(null=True, blank=True)
    last_rating = models.CharField(max_length=10, choices=RATING_CHOICES, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '记忆复习'
        verbose_name_plural = verbose_name
        ordering = ['next_review_at']


class CategoryMindMap(models.Model):
    """分类思维导图缓存（Agent 生成）。"""
    category = models.OneToOneField(
        Category, on_delete=models.CASCADE, related_name='mind_map', verbose_name='分类',
    )
    tree = models.JSONField(default=dict, verbose_name='导图树')
    used_llm = models.BooleanField(default=False, verbose_name='是否使用 Agent')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '分类思维导图'
        verbose_name_plural = verbose_name

    def __str__(self):
        return f'{self.category.name} 思维导图'


class DocumentMindMap(models.Model):
    """单篇文档思维导图缓存（Agent 生成）。"""
    document = models.OneToOneField(
        Document, on_delete=models.CASCADE, related_name='mind_map', verbose_name='文档',
    )
    tree = models.JSONField(default=dict, verbose_name='导图树')
    used_llm = models.BooleanField(default=False, verbose_name='是否使用 Agent')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '文档思维导图'
        verbose_name_plural = verbose_name

    def __str__(self):
        return f'{self.document.title} 思维导图'


class WrongQuestion(models.Model):
    """错题本条目，按艾宾浩斯曲线安排复习。"""
    SOURCE_CHOICES = [
        ('memory_card', '记忆卡片'),
        ('generated', '内容生成'),
        ('exam', '出卷'),
    ]
    QUESTION_TYPES = [
        ('choice', '选择题'),
        ('judge', '判断题'),
        ('short', '简答题'),
        ('calc', '计算题'),
        ('other', '其他'),
    ]

    front = models.TextField(verbose_name='题目/问题')
    back = models.TextField(verbose_name='答案')
    explanation = models.TextField(blank=True, verbose_name='解析')
    question_type = models.CharField(max_length=20, choices=QUESTION_TYPES, default='other')
    options = models.JSONField(default=list, blank=True, verbose_name='选项')
    source_type = models.CharField(max_length=20, choices=SOURCE_CHOICES, default='generated')
    concept_card = models.ForeignKey(
        ConceptCard, on_delete=models.SET_NULL, null=True, blank=True, related_name='wrong_questions',
    )
    document = models.ForeignKey(
        Document, on_delete=models.SET_NULL, null=True, blank=True, related_name='wrong_questions',
    )
    mastery = models.FloatField(default=0, verbose_name='掌握度')
    ease_factor = models.FloatField(default=2.5)
    interval_days = models.PositiveIntegerField(default=0)
    repetitions = models.PositiveIntegerField(default=0)
    ebbinghaus_stage = models.PositiveSmallIntegerField(default=0, verbose_name='复习阶段')
    next_review_at = models.DateTimeField(verbose_name='下次复习')
    last_review_at = models.DateTimeField(null=True, blank=True)
    last_rating = models.CharField(max_length=10, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '错题'
        verbose_name_plural = '错题本'
        ordering = ['next_review_at', '-created_at']

    def __str__(self):
        return self.front[:40]


class GeneratedContent(models.Model):
    GEN_TYPES = [
        ('summary', '摘要'),
        ('outline', '大纲'),
        ('qa', '问答'),
        ('article', '文章'),
        ('question', '出题'),
        ('explain', '解释'),
        ('exam', '出卷'),
        ('decision', '决策建议'),
    ]

    title = models.CharField(max_length=255, verbose_name='标题')
    gen_type = models.CharField(max_length=20, choices=GEN_TYPES, default='summary')
    prompt = models.TextField(blank=True, verbose_name='生成提示')
    content = models.TextField(verbose_name='生成内容')
    source_documents = models.ManyToManyField(Document, blank=True, related_name='generated_contents')
    citations = models.JSONField(default=list, blank=True, verbose_name='引用来源快照')
    rag_metadata = models.JSONField(default=dict, blank=True, verbose_name='检索与核验结果')
    used_llm = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '生成内容'
        verbose_name_plural = verbose_name
        ordering = ['-created_at']

    def __str__(self):
        return self.title


class AgentRun(models.Model):
    """调度执行快照；不代表可恢复的工作流检查点。"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.CharField(max_length=20)
    status = models.CharField(max_length=30, default='running')
    document_ids = models.JSONField(default=list)
    plan = models.JSONField(default=list)
    steps = models.JSONField(default=list)
    metrics = models.JSONField(default=dict)
    trace = models.JSONField(default=dict)
    error = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    cancel_requested_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']


class MemoryTrace(models.Model):
    """An encounter, its source, and the cues the user actually remembers."""
    document = models.OneToOneField(Document, on_delete=models.CASCADE, related_name='memory_trace')
    kind = models.CharField(max_length=20, default='concept')
    context = models.TextField(blank=True)
    source_url = models.URLField(max_length=1000, blank=True)
    encountered_at = models.DateField()
    cues = models.JSONField(default=list, blank=True)
    structured = models.JSONField(default=dict, blank=True)
    fingerprint = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-encountered_at', '-created_at']


class PaperStudy(models.Model):
    document = models.OneToOneField(Document, on_delete=models.CASCADE, related_name='paper_study')
    pages = models.JSONField(default=list, blank=True)
    assets = models.JSONField(default=list, blank=True)
    dossier = models.JSONField(default=dict, blank=True)
    extraction = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class BrainTask(models.Model):
    """Persisted role artifacts; a retry reuses successful, validated steps."""
    run = models.OneToOneField(AgentRun, on_delete=models.CASCADE, related_name='brain_task')
    kind = models.CharField(max_length=20)
    payload = models.JSONField(default=dict)
    result = models.JSONField(default=dict, blank=True)
    attempt = models.PositiveIntegerField(default=1)
    heartbeat_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-run__created_at']


class RecallAttempt(models.Model):
    """Immutable explicit recall observations, separate from model judgements."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    card = models.ForeignKey(ConceptCard, on_delete=models.CASCADE, related_name='recall_attempts')
    answer = models.TextField(blank=True)
    rating = models.CharField(max_length=10)
    feedback = models.JSONField(default=dict, blank=True)
    elapsed_ms = models.PositiveIntegerField(default=0)
    previous_interval = models.PositiveIntegerField(default=0)
    next_interval = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
