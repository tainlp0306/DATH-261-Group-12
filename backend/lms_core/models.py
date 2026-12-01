from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils import timezone

class User(AbstractUser):
    LEARNER = 'learner'
    INSTRUCTOR = 'instructor'
    ADMIN = 'admin'
    ROLE_CHOICES = [
        (LEARNER, 'Learner'),
        (INSTRUCTOR, 'Instructor'),
        (ADMIN, 'Admin'),
    ]
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=LEARNER)
    is_approved = models.BooleanField(default=True)
    
    def __str__(self):
        return f"{self.username} ({self.role})"

class Course(models.Model):
    title = models.CharField(max_length=255)
    description = models.TextField()
    instructor = models.ForeignKey(User, on_delete=models.CASCADE, related_name='courses')
    prerequisites = models.ManyToManyField('self', blank=True, symmetrical=False, related_name='required_by')
    is_published = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return self.title


class CourseRiskPolicy(models.Model):
    """Per-course early-warning thresholds. Missing row means the defaults."""

    course = models.OneToOneField(Course, on_delete=models.CASCADE, related_name='risk_policy')
    plan_days = models.PositiveIntegerField(default=28)
    min_enrolled_days = models.PositiveIntegerField(default=14)
    low_completion_ratio = models.FloatField(default=0.40)
    inactive_days = models.PositiveIntegerField(default=7)
    inactive_completion_below = models.FloatField(default=0.80)
    critical_inactive_days = models.PositiveIntegerField(default=14)
    quiz_fail_below = models.FloatField(default=5.0)
    quiz_streak_min = models.PositiveIntegerField(default=3)
    retention_min_attempts = models.PositiveIntegerField(default=5)
    retention_flag_below = models.FloatField(default=40.0)
    watch_score = models.FloatField(default=25)
    at_risk_score = models.FloatField(default=50)
    critical_score = models.FloatField(default=75)

class Module(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='modules')
    title = models.CharField(max_length=255)
    order = models.IntegerField(default=0)
    
    def __str__(self):
        return f"{self.course.title} - {self.title}"

class Lesson(models.Model):
    TYPE_CHOICES = [('text', 'Văn bản'), ('slide', 'Slide đính kèm'), ('video', 'Video Link')]
    
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name='lessons')
    title = models.CharField(max_length=255)
    lesson_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default='text')
    content = models.TextField(blank=True, null=True)
    media_url = models.URLField(blank=True, null=True)
    attached_file = models.FileField(upload_to='lessons/files/', blank=True, null=True)
    order = models.IntegerField(default=0)
    
    def __str__(self):
        return self.title

class Enrollment(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='enrollments')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='enrollments')
    enrolled_at = models.DateTimeField(auto_now_add=True)
    is_passed = models.BooleanField(default=False)

class LessonProgress(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='progress')
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE)
    is_completed = models.BooleanField(default=False)
    last_position = models.IntegerField(default=0)
    last_page = models.PositiveIntegerField(default=1)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

class Test(models.Model):
    TYPE_CHOICES = [('quiz', 'Trắc nghiệm'), ('file', 'Nộp tệp')]
    
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='tests')
    title = models.CharField(max_length=255)
    test_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default='quiz')
    time_limit_minutes = models.IntegerField(blank=True, null=True)
    
    def __str__(self):
        return self.title

class TestSubmission(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='submissions')
    test = models.ForeignKey(Test, on_delete=models.CASCADE)
    score = models.FloatField(blank=True, null=True)
    submitted_file_url = models.URLField(blank=True, null=True)
    submitted_file = models.FileField(upload_to='submissions/', blank=True, null=True)
    feedback = models.TextField(blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)

class Comment(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name='comments', null=True, blank=True)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='comments', null=True, blank=True)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

class Report(models.Model):
    reported_by = models.ForeignKey(User, on_delete=models.CASCADE)
    comment = models.ForeignKey(Comment, on_delete=models.CASCADE, null=True, blank=True)
    reason = models.TextField()
    is_resolved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

class Vocabulary(models.Model):
    """One practice item. The teacher picks the form; scheduling is not a choice."""

    TYPING = 'typing'
    STROKE = 'stroke'
    THEORY = 'theory'
    CHOICE = 'choice'
    KIND_CHOICES = [
        (TYPING, 'Gõ'),
        (STROKE, 'Vẽ nét'),
        (THEORY, 'Lý thuyết'),
        (CHOICE, 'Trắc nghiệm'),
    ]

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='vocabularies')
    word = models.CharField(max_length=255)
    meaning = models.CharField(max_length=255, blank=True)
    romaji = models.CharField(max_length=255, blank=True)
    prompt = models.TextField(blank=True)
    options = models.JSONField(default=list, blank=True)
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default=TYPING)
    stroke_data = models.JSONField(blank=True, null=True)
    in_queue = models.BooleanField(default=True)
    source_question = models.OneToOneField(
        'Question', null=True, blank=True, on_delete=models.CASCADE, related_name='review_item',
    )

class PracticeLog(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE)
    vocabulary = models.ForeignKey(Vocabulary, on_delete=models.CASCADE)
    is_correct = models.BooleanField(default=False)
    attempt_date = models.DateTimeField(auto_now_add=True)


class PracticeSchedule(models.Model):
    """Per learner, per item. The teacher never edits these fields."""

    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='practice_schedules')
    vocabulary = models.ForeignKey(Vocabulary, on_delete=models.CASCADE, related_name='schedules')
    due_at = models.DateTimeField()
    interval_days = models.PositiveIntegerField(default=0)
    last_incorrect_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['student', 'vocabulary'], name='unique_practice_schedule'),
        ]


class PracticeAttempt(models.Model):
    """One row for vocabulary practice and short activities, including writing."""

    TYPING = 'typing'
    STROKE = 'stroke'
    THEORY = 'theory'
    CHOICE = 'choice'
    QUIZ = 'quiz'
    VOCABULARY = 'vocabulary'
    WRITING = 'writing'
    KIND_CHOICES = [
        (TYPING, 'Gõ'),
        (STROKE, 'Vẽ nét'),
        (THEORY, 'Lý thuyết'),
        (CHOICE, 'Trắc nghiệm'),
        (QUIZ, 'Trắc nghiệm ngắn'),
        (VOCABULARY, 'Luyện từ vựng'),
        (WRITING, 'Luyện viết'),
    ]

    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='practice_attempts')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='practice_attempts')
    vocabulary = models.ForeignKey(Vocabulary, null=True, blank=True, on_delete=models.SET_NULL)
    activity = models.ForeignKey(
        'LearningActivity', null=True, blank=True, on_delete=models.SET_NULL,
    )
    practice_log = models.OneToOneField(
        PracticeLog, null=True, blank=True, on_delete=models.CASCADE, related_name='fact',
    )
    activity_attempt = models.OneToOneField(
        'LearningActivityAttempt', null=True, blank=True, on_delete=models.CASCADE, related_name='fact',
    )
    kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    is_correct = models.BooleanField(null=True, blank=True)
    score = models.FloatField(null=True, blank=True)
    attempted_at = models.DateTimeField(db_index=True)

class Quiz(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='quizzes')
    title = models.CharField(max_length=255)
    time_limit_minutes = models.IntegerField(default=15)



class QuizSubmission(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE)
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE)
    score = models.FloatField()
    submitted_at = models.DateTimeField(auto_now_add=True)


class Notification(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notifications')
    title = models.CharField(max_length=255, default='Thông báo')
    message = models.CharField(max_length=255)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='notifications', null=True, blank=True)
    target_url = models.CharField(max_length=500, blank=True)
    available_at = models.DateTimeField(null=True, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

class AdminLog(models.Model):
    admin = models.ForeignKey(User, on_delete=models.CASCADE)
    action = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

class EmailOTP(models.Model):
    PURPOSE_CHOICES = [
        ('registration', 'Registration'),
        ('password_reset', 'Password reset'),
    ]

    email = models.EmailField(db_index=True)
    purpose = models.CharField(max_length=20, choices=PURPOSE_CHOICES)
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(blank=True, null=True)
    attempts = models.PositiveSmallIntegerField(default=0)

class LessonPage(models.Model):
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name='pages')
    page_number = models.IntegerField(default=1)
    content = models.TextField()

    class Meta:
        ordering = ['page_number', 'id']

class SystemLog(models.Model):
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=255)
    timestamp = models.DateTimeField(auto_now_add=True)


class Assignment(models.Model):
    ASSIGNMENT_TYPES = [('quiz', 'Trắc nghiệm'), ('file', 'Bài tập nộp tệp')]
    REVIEW_MODES = [
        ('none', 'Không cho xem lại'),
        ('after_submission', 'Sau khi từng học viên nộp bài'),
        ('after_deadline', 'Sau hạn nộp'),
        ('manual', 'Khi giảng viên công bố'),
    ]
    
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='assignments')
    module = models.ForeignKey(
        Module,
        on_delete=models.CASCADE,
        related_name='assignments',
        null=True,
        blank=True,
    )
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    prompt_file = models.FileField(upload_to='assignments/prompts/', blank=True, null=True)
    assignment_type = models.CharField(max_length=20, choices=ASSIGNMENT_TYPES, default='quiz')
    is_published = models.BooleanField(default=True)
    publish_at = models.DateTimeField(blank=True, null=True)
    time_limit_minutes = models.IntegerField(blank=True, null=True) # Dành cho quiz
    max_attempts = models.PositiveIntegerField(blank=True, null=True)
    deadline = models.DateTimeField(blank=True, null=True) # Hạn chót nộp bài
    review_mode = models.CharField(max_length=24, choices=REVIEW_MODES, default='after_submission')
    review_released = models.BooleanField(default=False)
    review_show_score = models.BooleanField(default=True)
    review_show_submitted_answers = models.BooleanField(default=True)
    review_show_correct_answers = models.BooleanField(default=False)
    review_show_explanations = models.BooleanField(default=False)
    
    created_at = models.DateTimeField(auto_now_add=True)

    def review_available(self, submitted_at):
        if not submitted_at or self.review_mode == 'none':
            return False
        if self.review_mode == 'after_submission':
            return True
        if self.review_mode == 'after_deadline':
            return bool(self.deadline and self.deadline <= timezone.now())
        return self.review_mode == 'manual' and self.review_released

class Question(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name='questions')
    content = models.TextField()
    option_a = models.CharField(max_length=255)
    option_b = models.CharField(max_length=255)
    option_c = models.CharField(max_length=255)
    option_d = models.CharField(max_length=255)
    correct_option = models.CharField(max_length=1)
    explanation = models.TextField(blank=True)
    add_to_review = models.BooleanField(default=False)
    attachment = models.FileField(upload_to='assignments/questions/', blank=True, null=True)

class Submission(models.Model):
    IN_PROGRESS = 'in_progress'
    SUBMITTED = 'submitted'
    EXPIRED = 'expired'
    STATUS_CHOICES = [
        (IN_PROGRESS, 'Đang làm'),
        (SUBMITTED, 'Đã nộp'),
        (EXPIRED, 'Hết giờ'),
    ]

    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name='submissions')
    student = models.ForeignKey(User, on_delete=models.CASCADE)
    
    submitted_file = models.FileField(upload_to='submissions/files/', blank=True, null=True)
    
    score = models.FloatField(blank=True, null=True)
    feedback = models.TextField(blank=True, null=True)
    answers = models.JSONField(default=dict, blank=True)
    attempt_number = models.PositiveIntegerField(default=1)
    started_at = models.DateTimeField(default=timezone.now)
    submitted_at = models.DateTimeField(blank=True, null=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=SUBMITTED)

    class Meta:
        ordering = ['-started_at', '-id']
        indexes = [models.Index(fields=['student', 'assignment', '-started_at'], name='submission_student_assign_idx')]


class LearnerAccessSession(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='access_sessions')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='access_sessions')
    started_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_active_at = models.DateTimeField(default=timezone.now)
    active_seconds = models.PositiveIntegerField(default=0)

    class Meta:
        indexes = [
            models.Index(fields=['student', 'started_at'], name='access_student_started_idx'),
            models.Index(fields=['course', 'started_at'], name='access_course_started_idx'),
        ]


class LoginEvent(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='login_events')
    logged_in_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        indexes = [
            models.Index(fields=['user', 'logged_in_at'], name='login_user_time_idx'),
        ]


class LearningEvent(models.Model):
    LESSON_COMPLETED = 'lesson_completed'
    QUIZ_SUBMITTED = 'quiz_submitted'
    FILE_SUBMITTED = 'file_submitted'
    PRACTICE_ATTEMPT = 'practice_attempt'
    ACTIVITY_SUBMITTED = 'activity_submitted'
    ENROLLED = 'enrolled'
    EVENT_TYPES = [
        (LESSON_COMPLETED, 'Hoàn thành bài học'),
        (QUIZ_SUBMITTED, 'Nộp bài trắc nghiệm'),
        (FILE_SUBMITTED, 'Nộp bài tệp'),
        (PRACTICE_ATTEMPT, 'Luyện tập'),
        (ACTIVITY_SUBMITTED, 'Hoàn thành bài luyện tập ngắn'),
        (ENROLLED, 'Ghi danh khóa học'),
    ]

    actor = models.ForeignKey(
        User,
        null=True,
        on_delete=models.SET_NULL,
        related_name='learning_events',
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name='learning_events',
    )
    lesson = models.ForeignKey(Lesson, null=True, blank=True, on_delete=models.SET_NULL)
    assignment = models.ForeignKey(Assignment, null=True, blank=True, on_delete=models.SET_NULL)
    event_type = models.CharField(max_length=32, choices=EVENT_TYPES)
    payload = models.JSONField(default=dict, blank=True)
    occurred_at = models.DateTimeField(db_index=True)
    source = models.CharField(max_length=16, default='web')

    class Meta:
        indexes = [
            models.Index(fields=['course', 'occurred_at'], name='learn_evt_course_time_idx'),
            models.Index(fields=['actor', 'course', 'occurred_at'], name='learn_evt_actor_time_idx'),
        ]


class Intervention(models.Model):
    NOTIFY = 'notify'
    SUGGEST_REVIEW = 'suggest_review'
    ACTIONS = [
        (NOTIFY, 'Nhắc học viên'),
        (SUGGEST_REVIEW, 'Gợi ý ôn lại'),
    ]
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='interventions')
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='interventions_received')
    actor = models.ForeignKey(
        User,
        null=True,
        on_delete=models.SET_NULL,
        related_name='interventions_sent',
    )
    action = models.CharField(max_length=32, choices=ACTIONS)
    notification = models.ForeignKey(Notification, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)


class LearningActivity(models.Model):
    QUIZ = 'quiz'
    VOCABULARY = 'vocabulary'
    WRITING = 'writing'
    ACTIVITY_TYPES = [
        (QUIZ, 'Trắc nghiệm ngắn'),
        (VOCABULARY, 'Luyện từ vựng'),
        (WRITING, 'Luyện viết ký tự'),
    ]

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='learning_activities')
    module = models.ForeignKey(
        Module,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='learning_activities',
    )
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='created_activities')
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    activity_type = models.CharField(max_length=16, choices=ACTIVITY_TYPES)
    session_size = models.PositiveIntegerField(default=0)
    is_published = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class LearningActivityItem(models.Model):
    activity = models.ForeignKey(LearningActivity, on_delete=models.CASCADE, related_name='items')
    prompt = models.TextField()
    answer = models.CharField(max_length=255)
    options = models.JSONField(default=list, blank=True)
    order = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ['order', 'id']


class LearningActivityAttempt(models.Model):
    activity = models.ForeignKey(
        LearningActivity,
        on_delete=models.CASCADE,
        related_name='attempts',
    )
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='activity_attempts')
    responses = models.JSONField(default=list)
    drawn = models.JSONField(default=list, blank=True)
    score = models.FloatField(null=True, blank=True)
    completed_items = models.PositiveIntegerField(default=0)
    total_items = models.PositiveIntegerField(default=0)
    submitted = models.BooleanField(default=True)
    submitted_at = models.DateTimeField(auto_now_add=True)
        
