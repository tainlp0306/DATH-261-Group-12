from django.contrib.auth import get_user_model
from django.core import mail
from django.core.mail import EmailMultiAlternatives
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from rest_framework import status
from rest_framework.test import APITestCase
from smtplib import SMTPAuthenticationError
from storages.backends.s3 import S3Storage
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from config.settings import _normalize_email_password
from .email_backends import EmailDeliveryError, MailjetEmailBackend
from .models import (
	AdminLog, Assignment, Comment, Course, EmailOTP, Enrollment, Intervention, LearnerAccessSession, LearningActivity,
	LearningActivityAttempt, LearningActivityItem, LearningEvent, Lesson, LessonProgress,
	LoginEvent, Module, Notification, PracticeLog, PracticeSchedule, Question, Report, Submission, Test, TestSubmission,
	Vocabulary,)

User = get_user_model()


class DemoSlideMediaTests(SimpleTestCase):
	def test_demo_slide_is_available_when_debug_is_disabled(self):
		with override_settings(DEBUG=False):
			response = self.client.get('/media/lessons/files/slide_test.pdf')

		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(response['Content-Type'], 'application/pdf')
		self.assertTrue(response.streaming)
		self.assertTrue(b''.join(response.streaming_content).startswith(b'%PDF-'))


class SupabaseStorageTests(SimpleTestCase):
	def test_private_storage_generates_short_lived_signed_urls(self):
		storage = S3Storage(
			bucket_name='lingosphere',
			endpoint_url='https://project.supabase.co/storage/v1/s3',
			region_name='ap-southeast-1',
			access_key='test-access-key',
			secret_key='test-secret-key',
			addressing_style='path',
			signature_version='s3v4',
			querystring_auth=True,
			querystring_expire=300,
		)

		parsed_url = urlparse(storage.url('lessons/files/slide.pdf'))
		query = parse_qs(parsed_url.query)

		self.assertEqual(parsed_url.scheme, 'https')
		self.assertEqual(parsed_url.netloc, 'project.supabase.co')
		self.assertIn('/storage/v1/s3/lingosphere/lessons/files/slide.pdf', parsed_url.path)
		self.assertEqual(query['X-Amz-Expires'], ['300'])
		self.assertIn('X-Amz-Signature', query)

	def test_media_sync_requires_supabase_storage(self):
		with override_settings(SUPABASE_STORAGE_ENABLED=False):
			with self.assertRaises(CommandError):
				call_command('sync_media_to_supabase', stdout=StringIO())

	def test_media_sync_preserves_paths_and_does_not_replace_existing_files(self):
		with TemporaryDirectory() as media_root:
			file_path = Path(media_root) / 'lessons' / 'files' / 'slide.pdf'
			file_path.parent.mkdir(parents=True)
			file_path.write_bytes(b'%PDF-demo')

			with (
				override_settings(
					SUPABASE_STORAGE_ENABLED=True,
					MEDIA_ROOT=Path(media_root),
				),
				patch('lms_core.management.commands.sync_media_to_supabase.default_storage') as storage,
			):
				storage.exists.return_value = False
				call_command('sync_media_to_supabase', stdout=StringIO())
				self.assertEqual(storage.save.call_args.args[0], 'lessons/files/slide.pdf')
				self.assertEqual(storage.save.call_args.args[1].name, 'lessons/files/slide.pdf')

				storage.reset_mock()
				storage.exists.return_value = True
				call_command('sync_media_to_supabase', stdout=StringIO())
				storage.save.assert_not_called()


class TransactionalEmailBackendTests(SimpleTestCase):
	@override_settings(MAILJET_API_KEY='test-api-key', MAILJET_SECRET_KEY='test-secret-key')
	@patch('lms_core.email_backends.requests.post')
	def test_mailjet_backend_sends_plain_text_email_over_https(self, post):
		post.return_value.status_code = 200
		post.return_value.json.return_value = {'Messages': [{'Status': 'success'}]}
		message = EmailMultiAlternatives(
			'OTP verification',
			'Your code is 123456.',
			'LingoSphere <verified@example.com>',
			['Learner <learner@example.com>'],
		)

		sent = MailjetEmailBackend().send_messages([message])

		self.assertEqual(sent, 1)
		self.assertEqual(post.call_args.args[0], 'https://api.mailjet.com/v3.1/send')
		self.assertEqual(post.call_args.kwargs['auth'], ('test-api-key', 'test-secret-key'))
		payload = post.call_args.kwargs['json']['Messages'][0]
		self.assertEqual(payload['From'], {
			'Name': 'LingoSphere',
			'Email': 'verified@example.com',
		})
		self.assertEqual(payload['To'], [{
			'Name': 'Learner',
			'Email': 'learner@example.com',
		}])
		self.assertEqual(payload['TextPart'], 'Your code is 123456.')
		self.assertEqual(post.call_args.kwargs['timeout'], (5, 20))

	@override_settings(MAILJET_API_KEY='test-api-key', MAILJET_SECRET_KEY='test-secret-key')
	@patch('lms_core.email_backends.requests.post')
	def test_mailjet_backend_reports_provider_status_without_exposing_credentials(self, post):
		post.return_value.status_code = 401
		message = EmailMultiAlternatives(
			'OTP verification',
			'Your code is 123456.',
			'verified@example.com',
			['learner@example.com'],
		)

		with self.assertRaises(EmailDeliveryError) as error:
			MailjetEmailBackend().send_messages([message])

		self.assertEqual(error.exception.provider_status, 401)
		self.assertNotIn('test-api-key', str(error.exception))
		self.assertNotIn('test-secret-key', str(error.exception))

	@override_settings(MAILJET_API_KEY='test-api-key', MAILJET_SECRET_KEY='test-secret-key')
	@patch('lms_core.email_backends.requests.post')
	def test_mailjet_backend_rejects_unsuccessful_message_status(self, post):
		post.return_value.status_code = 200
		post.return_value.json.return_value = {'Messages': [{'Status': 'error'}]}
		message = EmailMultiAlternatives(
			'OTP verification',
			'Your code is 123456.',
			'verified@example.com',
			['learner@example.com'],
		)

		with self.assertRaisesMessage(EmailDeliveryError, 'Mailjet did not accept the email.'):
			MailjetEmailBackend().send_messages([message])

	@override_settings(MAILJET_API_KEY='', MAILJET_SECRET_KEY='')
	def test_mailjet_backend_fails_explicitly_when_credentials_are_missing(self):
		message = EmailMultiAlternatives(
			'OTP verification',
			'Your code is 123456.',
			'verified@example.com',
			['learner@example.com'],
		)

		with self.assertRaisesMessage(EmailDeliveryError, 'Mailjet API credentials are not configured.'):
			MailjetEmailBackend().send_messages([message])

	def test_gmail_app_password_whitespace_is_normalized_only_for_gmail(self):
		self.assertEqual(
			_normalize_email_password('smtp.gmail.com', 'abcd efgh ijkl mnop'),
			'abcdefghijklmnop',
		)
		self.assertEqual(
			_normalize_email_password('smtp.example.com', 'password with spaces'),
			'password with spaces',
		)


class AdminCourseManagementTests(APITestCase):
	def setUp(self):
		self.admin = User.objects.create_user(
			username='admin-user', password='test-password', role='admin'
		)
		self.instructor = User.objects.create_user(
			username='course-instructor', password='test-password', role='instructor'
		)
		self.course = Course.objects.create(
			title='Course title',
			description='Course description',
			instructor=self.instructor,
			is_published=False,
		)
		self.client.force_authenticate(self.admin)

	def test_admin_can_publish_course(self):
		response = self.client.put(
			reverse('course_detail', args=[self.course.pk]),
			{
				'title': self.course.title,
				'description': self.course.description,
				'is_published': True,
			},
			format='json',
		)

		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.course.refresh_from_db()
		self.assertTrue(self.course.is_published)

	def test_admin_can_delete_course(self):
		response = self.client.delete(reverse('course_detail', args=[self.course.pk]))

		self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
		self.assertFalse(Course.objects.filter(pk=self.course.pk).exists())
		self.assertTrue(AdminLog.objects.filter(admin=self.admin, action__contains=self.course.title).exists())


class AdminUserDeletionTests(APITestCase):
	def setUp(self):
		self.admin = User.objects.create_user(
			username='admin-user', password='test-password', role='admin'
		)
		self.learner = User.objects.create_user(
			username='learner-user', password='test-password', role='learner'
		)
		self.client.force_authenticate(self.admin)

	def test_admin_can_delete_another_user(self):
		response = self.client.delete(
			reverse('admin_user_delete', args=[self.learner.pk])
		)

		self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
		self.assertFalse(User.objects.filter(pk=self.learner.pk).exists())

	def test_admin_cannot_delete_own_account(self):
		response = self.client.delete(
			reverse('admin_user_delete', args=[self.admin.pk])
		)

		self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
		self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())


class InstructorDraftCourseTests(APITestCase):
	def setUp(self):
		self.instructor = User.objects.create_user(
			username='draft-instructor', password='test-password', role='instructor'
		)
		self.other = User.objects.create_user(
			username='other-draft-instructor', password='test-password', role='instructor'
		)
		self.learner = User.objects.create_user(
			username='draft-learner', password='test-password', role='learner'
		)
		self.draft = Course.objects.create(
			title='Unpublished kanji', description='Hidden draft',
			instructor=self.instructor, is_published=False,
		)
		self.published = Course.objects.create(
			title='Published kana', description='Visible course',
			instructor=self.instructor, is_published=True,
		)

	def test_catalog_hides_unpublished_courses(self):
		response = self.client.get(reverse('course_list_create'))
		titles = [course['title'] for course in response.data['results']]
		self.assertIn('Published kana', titles)
		self.assertNotIn('Unpublished kanji', titles)

	def test_instructor_lists_own_unpublished_courses(self):
		self.client.force_authenticate(self.instructor)
		response = self.client.get(reverse('instructor_course_list'))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		titles = {course['title'] for course in response.data}
		self.assertEqual(titles, {'Unpublished kanji', 'Published kana'})

		self.client.force_authenticate(self.other)
		response = self.client.get(reverse('instructor_course_list'))
		self.assertEqual(response.data, [])

	def test_anonymous_cannot_create_a_course(self):
		response = self.client.post(
			reverse('course_list_create'),
			{'title': 'Sneaky', 'description': 'Should fail', 'is_published': True},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

	def test_learner_cannot_enrol_in_unpublished_course(self):
		self.client.force_authenticate(self.learner)
		response = self.client.post(
			reverse('enrollment_list_create'),
			{'course': self.draft.pk},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
		self.assertFalse(Enrollment.objects.filter(student=self.learner, course=self.draft).exists())

	def test_prerequisites_can_be_cleared_and_accept_several_courses(self):
		first = Course.objects.create(title='First', description='A', instructor=self.instructor, is_published=True)
		second = Course.objects.create(title='Second', description='B', instructor=self.instructor, is_published=True)
		self.client.force_authenticate(self.instructor)
		response = self.client.put(
			reverse('course_detail', args=[self.draft.pk]),
			{
				'title': self.draft.title,
				'description': self.draft.description,
				'is_published': False,
				'prerequisites': [first.pk, second.pk],
			},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertCountEqual(response.data['prerequisites'], [first.pk, second.pk])

		response = self.client.put(
			reverse('course_detail', args=[self.draft.pk]),
			{
				'title': self.draft.title,
				'description': self.draft.description,
				'is_published': False,
				'prerequisites': [],
			},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(response.data['prerequisites'], [])
		self.assertEqual(self.draft.prerequisites.count(), 0)

	def test_other_instructor_cannot_edit_or_add_a_module(self):
		self.client.force_authenticate(self.other)
		response = self.client.put(
			reverse('course_detail', args=[self.published.pk]),
			{'title': 'Hijacked', 'description': 'Nope', 'is_published': True},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
		response = self.client.post(
			reverse('module_create'),
			{'course': self.draft.pk, 'title': 'Stolen chapter', 'order': 1},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
		self.assertFalse(Module.objects.filter(course=self.draft).exists())

class CourseOwnershipRegressionTests(APITestCase):
	def setUp(self):
		self.owner = User.objects.create_user(
			username='draft-owner', password='test-password', role='instructor'
		)
		self.other_instructor = User.objects.create_user(
			username='other-instructor', password='test-password', role='instructor'
		)
		self.admin = User.objects.create_user(
			username='course-admin', password='test-password', role='admin'
		)
		self.draft = Course.objects.create(
			title='Owner draft', description='Private course', instructor=self.owner,
		)
		self.module = Module.objects.create(course=self.draft, title='Draft module')
		self.lesson = Lesson.objects.create(module=self.module, title='Draft lesson')

	def test_instructor_can_list_and_open_own_unpublished_course(self):
		self.client.force_authenticate(self.owner)
		response = self.client.get(reverse('instructor_course_list'))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual([course['id'] for course in response.data], [self.draft.pk])
		response = self.client.get(reverse('course_list_create'))
		self.assertIn(self.draft.pk, [course['id'] for course in response.data['results']])
		response = self.client.get(reverse('course_detail', args=[self.draft.pk]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		response = self.client.get(reverse('instructor_course_detail', args=[self.draft.pk]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)

	def test_other_instructor_cannot_open_or_manage_another_instructors_draft(self):
		self.client.force_authenticate(self.other_instructor)
		self.assertEqual(
			self.client.get(reverse('instructor_course_list')).status_code,
			status.HTTP_200_OK,
		)
		self.assertNotIn(
			self.draft.pk,
			[course['id'] for course in self.client.get(reverse('instructor_course_list')).data],
		)
		self.assertEqual(
			self.client.get(reverse('course_detail', args=[self.draft.pk])).status_code,
			status.HTTP_404_NOT_FOUND,
		)
		self.assertEqual(
			self.client.get(reverse('instructor_course_detail', args=[self.draft.pk])).status_code,
			status.HTTP_404_NOT_FOUND,
		)
		self.assertEqual(
			self.client.put(
				reverse('course_detail', args=[self.draft.pk]),
				{'title': 'Changed', 'description': 'Changed'},
				format='json',
			).status_code,
			status.HTTP_404_NOT_FOUND,
		)
		self.assertEqual(
			self.client.post(
				reverse('module_create'),
				{'course': self.draft.pk, 'title': 'Injected module'},
				format='json',
			).status_code,
			status.HTTP_403_FORBIDDEN,
		)
		self.assertEqual(
			self.client.post(
				reverse('lesson_create'),
				{'module': self.module.pk, 'title': 'Injected lesson'},
				format='json',
			).status_code,
			status.HTTP_403_FORBIDDEN,
		)
		self.assertEqual(Module.objects.filter(course=self.draft).count(), 1)
		self.assertEqual(Lesson.objects.filter(module=self.module).count(), 1)

	def test_instructor_can_open_and_manage_own_draft_and_admin_can_open_it(self):
		self.client.force_authenticate(self.owner)
		response = self.client.post(
			reverse('module_create'),
			{'course': self.draft.pk, 'title': 'Owner module'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED)
		self.client.force_authenticate(self.admin)
		self.assertEqual(
			self.client.get(reverse('course_detail', args=[self.draft.pk])).status_code,
			status.HTTP_200_OK,
		)


class PasswordAndAdminAccountSafetyTests(APITestCase):
	def setUp(self):
		self.admin = User.objects.create_user(
			username='safe-admin', password='test-password', role='admin'
		)
		self.learner = User.objects.create_user(
			username='safe-learner', password='test-password', role='learner'
		)

	def test_admin_cannot_toggle_own_account_but_can_toggle_another_user(self):
		self.client.force_authenticate(self.admin)
		response = self.client.post(reverse('toggle_status', args=[self.admin.pk]))
		self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
		self.admin.refresh_from_db()
		self.assertTrue(self.admin.is_active)

		response = self.client.post(reverse('toggle_status', args=[self.learner.pk]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.learner.refresh_from_db()
		self.assertFalse(self.learner.is_active)

	def test_change_password_rejects_weak_password_and_accepts_strong_password(self):
		self.client.force_authenticate(self.learner)
		response = self.client.post(
			reverse('change_password'), {'new_password': 'weak'}, format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
		self.learner.refresh_from_db()
		self.assertTrue(self.learner.check_password('test-password'))

		response = self.client.post(
			reverse('change_password'),
			{'new_password': 'A-strong-password-834!'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.learner.refresh_from_db()
		self.assertTrue(self.learner.check_password('A-strong-password-834!'))


class NewFeatureApiTests(APITestCase):
	def setUp(self):
		self.admin = User.objects.create_user(
			username='feature-admin', password='test-password', role='admin'
		)
		self.instructor = User.objects.create_user(
			username='feature-instructor', password='test-password', role='instructor'
		)
		self.learner = User.objects.create_user(
			username='feature-learner', email='learner@example.com',
			password='test-password', role='learner'
		)
		self.course = Course.objects.create(
			title='Feature course', description='Course description',
			instructor=self.instructor, is_published=True,
		)

	def test_unpublished_course_details_are_private_to_owner_and_enrolled_learners(self):
		unpublished = Course.objects.create(
			title='Private draft', description='Not published', instructor=self.instructor,
			is_published=False,
		)
		self.client.force_authenticate(user=None)
		response = self.client.get(reverse('course_detail', args=[unpublished.pk]))
		self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

		self.client.force_authenticate(self.instructor)
		response = self.client.get(reverse('course_detail', args=[unpublished.pk]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.client.force_authenticate(self.learner)
		response = self.client.get(reverse('course_detail', args=[unpublished.pk]))
		self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
		Enrollment.objects.create(student=self.learner, course=unpublished)
		response = self.client.get(reverse('course_detail', args=[unpublished.pk]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)

	def test_course_and_module_updates_can_notify_enrolled_learners(self):
		Enrollment.objects.create(student=self.learner, course=self.course)
		self.client.force_authenticate(self.instructor)
		module_response = self.client.post(
			reverse('module_create'),
			{'course': self.course.pk, 'title': 'New module', 'order': 1},
			format='json',
		)
		self.assertEqual(module_response.status_code, status.HTTP_201_CREATED)
		self.assertEqual(Notification.objects.filter(user=self.learner).count(), 1)
		self.assertEqual(Notification.objects.get(user=self.learner).target_url, f'/courses/{self.course.id}')

		module_response = self.client.patch(
			reverse('module_detail', args=[module_response.data['id']]),
			{'title': 'Renamed module', 'notify_students': 'false'},
			format='json',
		)
		self.assertEqual(module_response.status_code, status.HTTP_200_OK)
		self.assertEqual(Notification.objects.filter(user=self.learner).count(), 1)

		response = self.client.patch(
			reverse('course_detail', args=[self.course.pk]),
			{'title': 'Updated course', 'notify_students': 'true'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(Notification.objects.filter(user=self.learner).count(), 2)

	@override_settings(
		EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
		FRONTEND_URL='http://localhost:5173',
	)
	def test_password_reset_sends_token_and_accepts_new_password(self):
		response = self.client.post(
			reverse('password_reset'), {'email': self.learner.email}, format='json'
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(len(mail.outbox), 1)
		query = parse_qs(urlparse(mail.outbox[0].body.split()[-1]).query)

		response = self.client.post(
			reverse('password_reset_confirm'),
			{
				'uid': query['uid'][0],
				'token': query['token'][0],
				'new_password': 'A-completely-new-secret-592!',
			},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.learner.refresh_from_db()
		self.assertTrue(self.learner.check_password('A-completely-new-secret-592!'))

	@override_settings(GOOGLE_OAUTH_CLIENT_ID='google-client-id')
	@patch('lms_core.views.id_token.verify_oauth2_token')
	def test_google_login_creates_learner_and_returns_jwt_pair(self, verify_token):
		verify_token.return_value = {
			'email': 'google-learner@example.com',
			'email_verified': True,
			'name': 'Google Learner',
		}
		response = self.client.post(
			reverse('google_login'), {'id_token': 'verified-token'}, format='json'
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertIn('access', response.data)
		self.assertIn('refresh', response.data)
		user = User.objects.get(email='google-learner@example.com')
		self.assertEqual(user.role, 'learner')
		self.assertEqual(LoginEvent.objects.filter(user=user).count(), 1)
		user.refresh_from_db()
		self.assertIsNotNone(user.last_login)

	def test_successful_password_login_is_recorded(self):
		response = self.client.post(
			reverse('token_obtain_pair'),
			{'username': self.learner.username, 'password': 'test-password'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(LoginEvent.objects.filter(user=self.learner).count(), 1)

	def test_learner_can_withdraw_own_enrollment_only(self):
		enrollment = Enrollment.objects.create(student=self.learner, course=self.course)
		self.client.force_authenticate(self.learner)
		response = self.client.delete(reverse('enrollment_detail', args=[enrollment.pk]))
		self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
		self.assertFalse(Enrollment.objects.filter(pk=enrollment.pk).exists())

	def test_course_instructor_can_create_file_assignment(self):
		self.client.force_authenticate(self.instructor)
		response = self.client.post(
			reverse('course_tests', args=[self.course.pk]),
			{'title': 'Submit project', 'test_type': 'file'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED)
		self.assertEqual(response.data['course'], self.course.pk)

	def test_file_submission_can_be_graded_and_notifies_student(self):
		Enrollment.objects.create(student=self.learner, course=self.course)
		test = Test.objects.create(course=self.course, title='Upload work', test_type='file')
		self.client.force_authenticate(self.learner)
		with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
			response = self.client.post(
				reverse('test_submissions', args=[test.pk]),
				{'submitted_file': SimpleUploadedFile('work.txt', b'answer')},
				format='multipart',
			)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED)
		submission = TestSubmission.objects.get(pk=response.data['id'])

		self.client.force_authenticate(self.instructor)
		response = self.client.patch(
			reverse('grade_submission', args=[submission.pk]),
			{'score': 9, 'feedback': 'Good work'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		submission.refresh_from_db()
		self.assertEqual(submission.score, 9)
		self.assertEqual(submission.feedback, 'Good work')
		self.assertTrue(Notification.objects.filter(user=self.learner).exists())

		self.client.force_authenticate(self.learner)
		response = self.client.get(reverse('notifications'))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(len(response.data), 1)
		response = self.client.patch(
			reverse('notifications'), {'ids': [response.data[0]['id']]}, format='json'
		)
		self.assertEqual(response.data['updated'], 1)
		self.assertTrue(Notification.objects.get(user=self.learner).is_read)

	def test_comment_report_and_user_status_change_are_recorded(self):
		comment = Comment.objects.create(user=self.learner, course=self.course, content='Reported text')
		self.client.force_authenticate(self.learner)
		response = self.client.post(
			reverse('reports'), {'comment': comment.pk, 'reason': 'Spam'}, format='json'
		)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED)
		report = Report.objects.get(reported_by=self.learner, comment=comment)

		self.client.force_authenticate(self.admin)
		response = self.client.get(reverse('admin_reports'))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(response.data[0]['id'], report.pk)
		response = self.client.patch(
			reverse('admin_report_detail', args=[report.pk]),
			{'is_resolved': True}, format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertTrue(Report.objects.get(pk=report.pk).is_resolved)

		response = self.client.post(
			reverse('toggle_status', args=[self.learner.pk]), format='json'
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertTrue(AdminLog.objects.filter(admin=self.admin, action__contains=self.learner.username).exists())
		response = self.client.get(reverse('admin_logs'))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertIn(self.learner.username, response.data[0]['action'])

	@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
	def test_registration_requires_email_otp(self):
		response = self.client.post(
			reverse('register'),
			{'username': 'otp-user', 'email': 'otp-user@example.com', 'password': 'Valid-Pass-237!'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

		response = self.client.post(
			reverse('request_registration_otp'),
			{'email': 'otp-user@example.com'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(len(mail.outbox), 1)
		otp = mail.outbox[0].body.split('là ')[1].split('.')[0]

		response = self.client.post(
			reverse('confirm_registration_otp'),
			{
				'username': 'otp-user',
				'email': 'otp-user@example.com',
				'password': 'Valid-Pass-237!',
				'role': 'learner',
				'otp': otp,
			},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED)
		self.assertEqual(User.objects.get(username='otp-user').email, 'otp-user@example.com')

	@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
	def test_instructor_registration_waits_for_admin_approval(self):
		self.client.post(
			reverse('request_registration_otp'),
			{'email': 'pending-instructor@example.com'},
			format='json',
		)
		otp = mail.outbox[0].body.split('là ')[1].split('.')[0]
		response = self.client.post(
			reverse('confirm_registration_otp'),
			{
				'username': 'pending-instructor',
				'email': 'pending-instructor@example.com',
				'password': 'Valid-Pass-237!',
				'role': 'instructor',
				'otp': otp,
			},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED)
		self.assertTrue(response.data['approval_required'])
		instructor = User.objects.get(username='pending-instructor')
		self.assertFalse(instructor.is_active)
		self.assertFalse(instructor.is_approved)
		login_response = self.client.post(
			reverse('token_obtain_pair'),
			{'username': instructor.username, 'password': 'Valid-Pass-237!'},
			format='json',
		)
		self.assertEqual(login_response.status_code, status.HTTP_401_UNAUTHORIZED)
		email_login_response = self.client.post(
			reverse('token_obtain_pair'),
			{'username': instructor.email, 'password': 'Valid-Pass-237!'},
			format='json',
		)
		self.assertEqual(email_login_response.status_code, status.HTTP_401_UNAUTHORIZED)
		self.assertIn('chờ quản trị viên phê duyệt', email_login_response.data['detail'])

		learner = User.objects.create_user(
			username='approval-test-learner', password='test-password', role='learner',
		)
		self.client.force_authenticate(learner)
		self.assertEqual(
			self.client.post(reverse('admin_instructor_approve', args=[instructor.pk])).status_code,
			status.HTTP_403_FORBIDDEN,
		)
		self.client.force_authenticate(self.admin)
		response = self.client.get(reverse('admin_instructor_requests'))
		self.assertEqual([item['id'] for item in response.data], [instructor.pk])
		response = self.client.post(reverse('admin_instructor_approve', args=[instructor.pk]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		instructor.refresh_from_db()
		self.assertTrue(instructor.is_active)
		self.assertTrue(instructor.is_approved)

	def test_login_accepts_registered_email(self):
		response = self.client.post(
			reverse('token_obtain_pair'),
			{'username': self.learner.email.upper(), 'password': 'test-password'},
			format='json',
		)

		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertIn('access', response.data)

	def test_admin_user_list_includes_users_beyond_default_page_size(self):
		for index in range(15):
			User.objects.create_user(
				username=f'listed-user-{index}',
				email=f'listed-user-{index}@example.com',
				password='test-password',
				role='learner',
			)
		self.client.force_authenticate(self.admin)

		response = self.client.get(reverse('admin_user_list'))

		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(len(response.data), User.objects.count())
		self.assertIn(
			'listed-user-14@example.com',
			{user['email'] for user in response.data},
		)

	@override_settings(
		EMAIL_BACKEND='lms_core.email_backends.MailjetEmailBackend',
		MAILJET_API_KEY='test-api-key',
		MAILJET_SECRET_KEY='test-secret-key',
		DEFAULT_FROM_EMAIL='LingoSphere <verified@example.com>',
	)
	@patch('lms_core.email_backends.requests.post')
	def test_registration_otp_uses_mailjet_transactional_api(self, post):
		post.return_value.status_code = 200
		post.return_value.json.return_value = {'Messages': [{'Status': 'success'}]}

		response = self.client.post(
			reverse('request_registration_otp'),
			{'email': 'new-learner@example.com'},
			format='json',
		)

		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(post.call_count, 1)
		payload = post.call_args.kwargs['json']['Messages'][0]
		self.assertEqual(payload['To'][0]['Email'], 'new-learner@example.com')
		self.assertIn('Mã xác minh của bạn là ', payload['TextPart'])
		self.assertEqual(EmailOTP.objects.filter(
			email='new-learner@example.com',
			purpose='registration',
		).count(), 1)

	@patch('lms_core.views.send_mail', side_effect=SMTPAuthenticationError(535, b'auth rejected'))
	def test_otp_email_failure_is_reported_without_logging_recipient(self, send_mail_mock):
		with self.assertLogs('lms_core.views', level='ERROR') as captured:
			response = self.client.post(
				reverse('request_registration_otp'),
				{'email': 'private-recipient@example.com'},
				format='json',
			)

		self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
		self.assertEqual(response.data['error'], 'Không gửi được email xác thực. Vui lòng thử lại sau.')
		self.assertFalse(EmailOTP.objects.filter(email='private-recipient@example.com').exists())
		self.assertNotIn('private-recipient@example.com', '\n'.join(captured.output))
		self.assertNotIn('auth rejected', '\n'.join(captured.output))
		send_mail_mock.assert_called_once()

	@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
	def test_password_reset_otp_changes_password(self):
		response = self.client.post(
			reverse('request_otp'), {'email': self.learner.email}, format='json'
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		otp = mail.outbox[0].body.split('là ')[1].split('.')[0]
		new_password = 'New-Password-Safe-672!'

		response = self.client.post(
			reverse('confirm_otp'),
			{'email': self.learner.email, 'otp': otp, 'new_password': new_password},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.learner.refresh_from_db()
		self.assertTrue(self.learner.check_password(new_password))

	def test_course_listing_is_paginated_and_searchable(self):
		for index in range(13):
			Course.objects.create(
				title=f'Paged course {index:02}',
				description='Pagination sample',
				instructor=self.instructor,
				is_published=True,
			)
		response = self.client.get(reverse('course_list_create'), {'page': 1, 'search': 'Paged'})
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(response.data['count'], 13)
		self.assertEqual(len(response.data['results']), 12)
		response = self.client.get(reverse('course_list_create'), {'page': 2, 'search': 'Paged'})
		self.assertEqual(len(response.data['results']), 1)

	def test_learner_can_leave_course_by_course_id(self):
		Enrollment.objects.create(student=self.learner, course=self.course)
		self.client.force_authenticate(self.learner)
		response = self.client.delete(reverse('enrollment_leave', args=[self.course.pk]))
		self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
		self.assertFalse(Enrollment.objects.filter(student=self.learner, course=self.course).exists())

	def test_instructor_can_upload_lesson_attachment(self):
		module = Module.objects.create(course=self.course, title='Materials')
		self.client.force_authenticate(self.instructor)
		with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
			response = self.client.post(
				reverse('lesson_create'),
				{
					'module': module.pk,
					'title': 'Downloadable lesson',
				'lesson_type': 'text',
				'content': 'Lesson notes',
				'order': 1,
					'attached_file': SimpleUploadedFile('notes.pdf', b'%PDF-lesson'),
				},
				format='multipart',
			)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED)
		self.assertIn('notes.pdf', response.data['attached_file'])

	def test_slide_lesson_returns_uploaded_material_and_pages(self):
		module = Module.objects.create(course=self.course, title='Slide module')
		self.client.force_authenticate(self.instructor)
		with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
			response = self.client.post(
				reverse('lesson_create'),
				{
					'module': module.pk,
					'title': 'Slide lesson',
					'lesson_type': 'slide',
					'content': 'Read the attached slides.',
					'attached_file': SimpleUploadedFile('slides.pdf', b'%PDF-test'),
				},
				format='multipart',
			)
			self.assertEqual(response.status_code, status.HTTP_201_CREATED)
			self.assertIn('slides.pdf', response.data['attached_file'])
			lesson = Lesson.objects.get(pk=response.data['id'])
			from .models import LessonPage
			LessonPage.objects.create(lesson=lesson, page_number=1, content='Slide page one')
			detail = self.client.get(reverse('lesson_detail', args=[lesson.pk]))
			self.assertEqual(detail.status_code, status.HTTP_200_OK)
			self.assertEqual(detail.data['pages'][0]['content'], 'Slide page one')

	def test_instructor_can_create_and_update_lesson_pages_with_progress_content(self):
		module = Module.objects.create(course=self.course, title='Multi-page module')
		Enrollment.objects.create(student=self.learner, course=self.course)
		self.client.force_authenticate(self.instructor)

		response = self.client.post(
			reverse('lesson_create'),
			{
				'module': module.pk,
				'title': 'Paged lesson',
				'lesson_type': 'text',
				'content': 'Page one\n\n[[PAGE]]\n\nPage two',
				'pages': json.dumps([{'content': 'Page one'}, {'content': 'Page two'}]),
				'order': 1,
			},
			format='multipart',
		)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
		lesson_id = response.data['id']
		self.assertEqual([page['content'] for page in response.data['pages']], ['Page one', 'Page two'])

		response = self.client.patch(
			reverse('lesson_detail', args=[lesson_id]),
			{
				'content': 'Updated page one\n\n[[PAGE]]\n\nUpdated page two',
				'pages': json.dumps([{'content': 'Updated page one'}, {'content': 'Updated page two'}]),
				'notify_students': 'false',
			},
			format='multipart',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
		self.assertEqual(response.data['pages'][1]['content'], 'Updated page two')
		self.assertEqual(Notification.objects.filter(user=self.learner).count(), 1)

		response = self.client.patch(
			reverse('lesson_detail', args=[lesson_id]),
			{
				'content': 'Final page',
				'pages': json.dumps([{'content': 'Final page'}]),
			},
			format='multipart',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(Notification.objects.filter(user=self.learner).count(), 2)
		notification = Notification.objects.filter(user=self.learner).order_by('-id').first()
		self.assertEqual(notification.target_url, f'/courses/{self.course.id}/lessons/{lesson_id}')

	def test_instructor_course_options_include_owned_draft_for_prerequisites(self):
		draft = Course.objects.create(
			title='Prerequisite draft', description='Draft', instructor=self.instructor,
		)
		self.client.force_authenticate(self.instructor)
		response = self.client.get(reverse('instructor_course_options'))
		self.assertIn(draft.pk, [course['id'] for course in response.data])

	def test_prerequisites_are_returned_and_cannot_reference_the_same_course(self):
		prerequisite = Course.objects.create(
			title='Prerequisite', description='Intro', instructor=self.instructor,
		)
		self.client.force_authenticate(self.instructor)
		response = self.client.put(
			reverse('course_detail', args=[self.course.pk]),
			{
				'title': self.course.title,
				'description': self.course.description,
				'is_published': True,
				'prerequisites': [prerequisite.pk],
			},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(response.data['prerequisites'], [prerequisite.pk])

		response = self.client.put(
			reverse('course_detail', args=[self.course.pk]),
			{
				'title': self.course.title,
				'description': self.course.description,
				'is_published': True,
				'prerequisites': [self.course.pk],
			},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

	def test_last_page_is_saved_and_returned_in_course_progress(self):
		lesson = Lesson.objects.create(
			module=Module.objects.create(course=self.course, title='Pages'),
			title='Long lesson',
		)
		Enrollment.objects.create(student=self.learner, course=self.course)
		self.client.force_authenticate(self.learner)
		response = self.client.post(
			reverse('lesson_progress_update', args=[lesson.pk]),
			{'last_page': 3},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(LessonProgress.objects.get(student=self.learner, lesson=lesson).last_page, 3)
		response = self.client.get(reverse('student_course_progress', args=[self.course.pk]))
		self.assertEqual(response.data[0]['last_page'], 3)

	def test_course_outline_defers_lesson_content_until_detail_request(self):
		lesson = Lesson.objects.create(
			module=Module.objects.create(course=self.course, title='Outline module'),
			title='Deferred body',
			content='This body loads only after selecting the lesson.',
		)
		response = self.client.get(reverse('course_detail', args=[self.course.pk]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		outline_lesson = response.data['modules'][0]['lessons'][0]
		self.assertEqual(outline_lesson['id'], lesson.pk)
		self.assertNotIn('content', outline_lesson)

		response = self.client.get(reverse('lesson_detail', args=[lesson.pk]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(response.data['content'], lesson.content)

	def test_notification_confirmation_is_scoped_to_requesting_user(self):
		notification = Notification.objects.create(
			user=self.learner, title='Update', message='New class material', course=self.course,
		)
		self.client.force_authenticate(self.instructor)
		response = self.client.post(reverse('notification_confirm', args=[notification.pk]))
		self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
		self.learner.refresh_from_db()
		self.assertFalse(notification.is_read)

		self.client.force_authenticate(self.learner)
		response = self.client.post(reverse('notification_confirm', args=[notification.pk]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertTrue(response.data['is_read'])

	def test_course_announcement_reaches_enrolled_students_and_sender(self):
		Enrollment.objects.create(student=self.learner, course=self.course)
		self.client.force_authenticate(self.instructor)
		response = self.client.post(
			reverse('course_announcement', args=[self.course.pk]),
			{'title': 'Schedule', 'message': 'Class begins Monday'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED)
		self.assertEqual(response.data['created'], 2)
		self.assertEqual(Notification.objects.filter(course=self.course).count(), 2)

		another_instructor = User.objects.create_user(
			username='other-instructor', password='test-password', role='instructor'
		)
		self.client.force_authenticate(another_instructor)
		response = self.client.post(
			reverse('course_announcement', args=[self.course.pk]),
			{'title': 'Unauthorized', 'message': 'Should not send'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class AssignmentAssessmentApiTests(APITestCase):
	def setUp(self):
		self.instructor = User.objects.create_user(
			username='assignment-instructor', password='test-password', role='instructor'
		)
		self.learner = User.objects.create_user(
			username='assignment-learner', password='test-password', role='learner'
		)
		self.course = Course.objects.create(
			title='Assignment course', description='Assessment API course',
			instructor=self.instructor, is_published=True,
		)

	def test_instructor_creates_quiz_and_learner_submits_answers_with_history(self):
		self.client.force_authenticate(self.instructor)
		response = self.client.post(
			reverse('course_assignments', args=[self.course.pk]),
			{
				'title': 'Chapter quiz',
				'assignment_type': 'quiz',
				'time_limit_minutes': 5,
				'max_attempts': 2,
				'questions': [{
					'content': 'Choose the correct option',
					'option_a': 'A', 'option_b': 'B', 'option_c': 'C', 'option_d': 'D',
					'correct_option': 'B',
				}],
			},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED)
		self.assertEqual(response.data['max_attempts'], 2)
		self.assertEqual(response.data['questions'][0]['correct_option'], 'B')
		assignment = Assignment.objects.get(pk=response.data['id'])
		question = Question.objects.get(assignment=assignment)
		Enrollment.objects.create(student=self.learner, course=self.course)

		self.client.force_authenticate(self.learner)
		response = self.client.post(
			reverse('submit_assignment', args=[assignment.pk]),
			{'answers': {str(question.pk): 'B'}},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(response.data['score'], 10)
		response = self.client.get(reverse('assignment_submissions', args=[assignment.pk]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(response.data[0]['score'], 10)
		self.assertNotIn('answers', response.data[0])
		response = self.client.get(reverse(
			'assignment_submission_review', args=[assignment.pk, response.data[0]['id']],
		))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(response.data['questions'][0]['selected_option'], 'B')
		self.assertNotIn('correct_option', response.data['questions'][0])
		new_attempt = self.client.post(
			reverse('assignment_attempt_start', args=[assignment.pk]),
			format='json',
		)
		self.assertEqual(new_attempt.status_code, status.HTTP_201_CREATED)
		second_submission = self.client.post(
			reverse('submit_assignment', args=[assignment.pk]),
			{'submission_id': new_attempt.data['id'], 'answers': {str(question.pk): 'A'}},
			format='json',
		)
		self.assertEqual(second_submission.status_code, status.HTTP_200_OK)
		self.assertEqual(second_submission.data['attempt_number'], 2)
		self.assertEqual(Submission.objects.filter(assignment=assignment, student=self.learner).count(), 2)

		self.client.force_authenticate(self.instructor)
		response = self.client.get(reverse('assignment_grading', args=[assignment.pk]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(response.data['questions'][0]['correct_option'], 'B')
		self.assertEqual(response.data['submissions'][0]['answers'][str(question.pk)], 'B')

	def test_other_instructor_cannot_view_course_assignments_or_grading_data(self):
		assignment = Assignment.objects.create(
			course=self.course, title='Private quiz', assignment_type='quiz',
		)
		other = User.objects.create_user(
			username='unrelated-instructor', password='test-password', role='instructor',
		)
		self.client.force_authenticate(other)
		self.assertEqual(
			self.client.get(reverse('course_assignments', args=[self.course.pk])).status_code,
			status.HTTP_403_FORBIDDEN,
		)
		self.assertEqual(
			self.client.get(reverse('assignment_grading', args=[assignment.pk])).status_code,
			status.HTTP_403_FORBIDDEN,
		)

	def test_attempt_answers_are_saved_across_resume_and_attempt_limit_is_enforced(self):
		assignment = Assignment.objects.create(
			course=self.course,
			title='Limited quiz',
			assignment_type='quiz',
			max_attempts=1,
		)
		question = Question.objects.create(
			assignment=assignment,
			content='Choose the correct option',
			option_a='A', option_b='B', option_c='C', option_d='D',
			correct_option='C',
		)
		Enrollment.objects.create(student=self.learner, course=self.course)
		self.client.force_authenticate(self.learner)

		started = self.client.post(reverse('assignment_attempt_start', args=[assignment.pk]), format='json')
		self.assertEqual(started.status_code, status.HTTP_201_CREATED)
		saved = self.client.patch(
			reverse('assignment_attempt_answers', args=[assignment.pk, started.data['id']]),
			{'answers': {str(question.pk): 'C'}},
			format='json',
		)
		self.assertEqual(saved.status_code, status.HTTP_200_OK)

		resumed = self.client.post(reverse('assignment_attempt_start', args=[assignment.pk]), format='json')
		self.assertEqual(resumed.status_code, status.HTTP_201_CREATED)
		self.assertEqual(resumed.data['id'], started.data['id'])
		self.assertEqual(resumed.data['answers'], {str(question.pk): 'C'})

		submitted = self.client.post(
			reverse('submit_assignment', args=[assignment.pk]),
			{'submission_id': resumed.data['id'], 'answers': {}},
			format='json',
		)
		self.assertEqual(submitted.status_code, status.HTTP_200_OK)
		self.assertEqual(submitted.data['score'], 10)
		self.assertEqual(
			self.client.post(reverse('assignment_attempt_start', args=[assignment.pk]), format='json').status_code,
			status.HTTP_400_BAD_REQUEST,
		)
		self.assertEqual(
			self.client.post(
				reverse('submit_assignment', args=[assignment.pk]),
				{'answers': {str(question.pk): 'C'}},
				format='json',
			).status_code,
			status.HTTP_400_BAD_REQUEST,
		)

	def test_instructor_can_clear_optional_attempt_limit(self):
		assignment = Assignment.objects.create(
			course=self.course,
			title='Optional limit quiz',
			assignment_type='quiz',
			max_attempts=3,
		)
		Question.objects.create(
			assignment=assignment,
			content='Question',
			option_a='A', option_b='B', option_c='C', option_d='D',
			correct_option='A',
		)
		self.client.force_authenticate(self.instructor)
		response = self.client.patch(
			reverse('assignment_detail', args=[assignment.pk]),
			{'max_attempts': ''},
			format='multipart',
		)

		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertIsNone(response.data['max_attempts'])
		assignment.refresh_from_db()
		self.assertIsNone(assignment.max_attempts)

	def test_review_policy_hides_results_until_manual_release_and_filters_content(self):
		assignment = Assignment.objects.create(
			course=self.course,
			title='Released quiz',
			assignment_type='quiz',
			review_mode='manual',
			review_show_score=False,
			review_show_correct_answers=True,
			review_show_explanations=True,
		)
		question = Question.objects.create(
			assignment=assignment,
			content='Question',
			option_a='A', option_b='B', option_c='C', option_d='D',
			correct_option='A',
			explanation='This is the explanation.',
		)
		Enrollment.objects.create(student=self.learner, course=self.course)
		self.client.force_authenticate(self.learner)
		assignment_detail = self.client.get(reverse('assignment_detail', args=[assignment.pk]))
		self.assertNotIn('correct_option', assignment_detail.data['questions'][0])
		self.assertNotIn('explanation', assignment_detail.data['questions'][0])
		submitted = self.client.post(
			reverse('submit_assignment', args=[assignment.pk]),
			{'answers': {str(question.pk): 'B'}},
			format='json',
		)
		self.assertEqual(submitted.status_code, status.HTTP_200_OK)
		self.assertNotIn('score', submitted.data)
		self.assertFalse(submitted.data['review_available'])
		history = self.client.get(reverse('assignment_submissions', args=[assignment.pk]))
		self.assertNotIn('score', history.data[0])
		self.assertEqual(
			self.client.get(reverse(
				'assignment_submission_review', args=[assignment.pk, submitted.data['id']],
			)).status_code,
			status.HTTP_403_FORBIDDEN,
		)

		self.client.force_authenticate(self.instructor)
		released = self.client.patch(
			reverse('assignment_detail', args=[assignment.pk]),
			{'review_released': True},
			format='json',
		)
		self.assertEqual(released.status_code, status.HTTP_200_OK)
		self.client.force_authenticate(self.learner)
		review = self.client.get(reverse(
			'assignment_submission_review', args=[assignment.pk, submitted.data['id']],
		))
		self.assertEqual(review.status_code, status.HTTP_200_OK)
		self.assertIsNone(review.data['score'])
		self.assertEqual(review.data['questions'][0]['correct_option'], 'A')
		self.assertEqual(review.data['questions'][0]['explanation'], 'This is the explanation.')

	def test_profile_summary_tracks_access_sessions_and_course_grades(self):
		Enrollment.objects.create(student=self.learner, course=self.course)
		assignment = Assignment.objects.create(
			course=self.course, title='Profile quiz', assignment_type='quiz',
		)
		question = Question.objects.create(
			assignment=assignment, content='Question',
			option_a='A', option_b='B', option_c='C', option_d='D',
			correct_option='A',
		)
		self.client.force_authenticate(self.learner)
		self.client.post(
			reverse('submit_assignment', args=[assignment.pk]),
			{'answers': {str(question.pk): 'A'}},
			format='json',
		)

		first_access = timezone.now()
		for timestamp in (
			first_access,
			first_access + timedelta(minutes=1),
			first_access + timedelta(minutes=6),
		):
			with patch('lms_core.views.timezone.now', return_value=timestamp):
				response = self.client.post(
					reverse('profile_access_activity'),
					{'course_id': self.course.pk},
					format='json',
				)
				self.assertEqual(response.status_code, status.HTTP_200_OK)

		self.assertEqual(
			LearnerAccessSession.objects.filter(student=self.learner, course=self.course).count(),
			2,
		)
		summary = self.client.get(reverse('profile_summary'))
		self.assertEqual(summary.status_code, status.HTTP_200_OK)
		self.assertEqual(summary.data['visits_this_week'], 2)
		self.assertGreaterEqual(summary.data['active_seconds_this_week'], 60)
		self.assertEqual(summary.data['logins_this_week'], 0)
		self.assertEqual(len(summary.data['daily_logins']), 7)
		self.assertEqual(summary.data['courses'][0]['grades'][0]['score'], 10)

	def test_profile_summary_counts_successful_logins_for_the_current_week(self):
		now = timezone.now()
		with patch('lms_core.views.timezone.now', return_value=now):
			LoginEvent.objects.create(user=self.learner, logged_in_at=now)
			LoginEvent.objects.create(user=self.learner, logged_in_at=now)

		self.client.force_authenticate(self.learner)
		with patch('lms_core.views.timezone.now', return_value=now):
			summary = self.client.get(reverse('profile_summary'))
		self.assertEqual(summary.status_code, status.HTTP_200_OK)
		self.assertEqual(summary.data['logins_this_week'], 2)
		today = now.date().isoformat()
		today_summary = next(item for item in summary.data['daily_logins'] if item['date'] == today)
		self.assertEqual(today_summary['logins'], 2)
		self.assertEqual(summary.data['latest_login'], now)

	def test_editing_quiz_recalculates_existing_submission_score(self):
		assignment = Assignment.objects.create(
			course=self.course, title='Editable quiz', assignment_type='quiz',
		)
		question = Question.objects.create(
			assignment=assignment, content='Question', option_a='A', option_b='B',
			option_c='C', option_d='D', correct_option='A',
		)
		Enrollment.objects.create(student=self.learner, course=self.course)
		submission = Submission.objects.create(
			assignment=assignment,
			student=self.learner,
			score=10,
			answers={str(question.pk): 'A'},
		)

		self.client.force_authenticate(self.instructor)
		response = self.client.patch(
			reverse('assignment_detail', args=[assignment.pk]),
			{
				'title': 'Updated quiz',
				'questions': [{
					'content': 'Question updated',
					'option_a': 'A',
					'option_b': 'B',
					'option_c': 'C',
					'option_d': 'D',
					'correct_option': 'B',
				}],
			},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
		submission.refresh_from_db()
		self.assertEqual(submission.score, 0)
		self.assertEqual(response.data['questions'][0]['correct_option'], 'B')
		notification = Notification.objects.get(user=self.learner)
		self.assertEqual(notification.target_url, f'/courses/{self.course.id}/assignments/{assignment.id}')

	def test_scheduled_assignment_and_notification_open_at_the_scheduled_time(self):
		opens_at = timezone.now() + timedelta(hours=1)
		assignment = Assignment.objects.create(
			course=self.course,
			title='Scheduled quiz',
			assignment_type='quiz',
			is_published=True,
			publish_at=opens_at,
		)
		question = Question.objects.create(
			assignment=assignment, content='Question', option_a='A', option_b='B',
			option_c='C', option_d='D', correct_option='A',
		)
		Enrollment.objects.create(student=self.learner, course=self.course)
		Notification.objects.create(
			user=self.learner,
			course=self.course,
			title='Scheduled assignment',
			message='Will be available later',
			target_url=f'/courses/{self.course.id}/assignments/{assignment.id}',
			available_at=opens_at,
		)
		self.client.force_authenticate(self.learner)
		self.assertEqual(self.client.get(reverse('course_assignments', args=[self.course.pk])).data, [])
		self.assertEqual(self.client.get(reverse('assignment_detail', args=[assignment.pk])).status_code, status.HTTP_404_NOT_FOUND)
		self.assertEqual(self.client.get(reverse('notifications')).data, [])
		self.assertEqual(
			self.client.post(
				reverse('submit_assignment', args=[assignment.pk]),
				{'answers': {str(question.pk): 'A'}},
				format='json',
			).status_code,
			status.HTTP_403_FORBIDDEN,
		)

		with patch('lms_core.views.timezone.now', return_value=opens_at + timedelta(seconds=1)):
			self.assertEqual(len(self.client.get(reverse('course_assignments', args=[self.course.pk])).data), 1)
			self.assertEqual(self.client.get(reverse('assignment_detail', args=[assignment.pk])).status_code, status.HTTP_200_OK)
			self.assertEqual(len(self.client.get(reverse('notifications')).data), 1)
			response = self.client.post(
				reverse('submit_assignment', args=[assignment.pk]),
				{'answers': {str(question.pk): 'A'}},
				format='json',
			)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(response.data['score'], 10)

	def test_assignment_prompt_and_question_attachments_are_available_to_learners(self):
		Enrollment.objects.create(student=self.learner, course=self.course)
		self.client.force_authenticate(self.instructor)
		with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
			file_assignment = self.client.post(
				reverse('course_assignments', args=[self.course.pk]),
				{
					'title': 'File prompt',
					'assignment_type': 'file',
					'module': '',
					'deadline': '',
					'prompt_file': SimpleUploadedFile('prompt.pdf', b'%PDF-prompt'),
					'questions': '[]',
				},
				format='multipart',
			)
			self.assertEqual(file_assignment.status_code, status.HTTP_201_CREATED, file_assignment.data)
			self.assertIn('prompt.pdf', file_assignment.data['prompt_file'])
			self.assertIsNone(file_assignment.data['module'])

			quiz = self.client.post(
				reverse('course_assignments', args=[self.course.pk]),
				{
					'title': 'Quiz with image',
					'assignment_type': 'quiz',
					'questions': [{
						'content': 'See image',
						'option_a': 'A', 'option_b': 'B', 'option_c': 'C', 'option_d': 'D',
						'correct_option': 'A',
					}],
				},
				format='json',
			)
			self.assertEqual(quiz.status_code, status.HTTP_201_CREATED, quiz.data)
			question_id = quiz.data['questions'][0]['id']
			upload = self.client.post(
				reverse('question_attachment', args=[question_id]),
				{'attachment': SimpleUploadedFile('diagram.png', b'fake-image-data', content_type='image/png')},
				format='multipart',
			)
			self.assertEqual(upload.status_code, status.HTTP_200_OK, upload.data)

		self.client.force_authenticate(self.learner)
		response = self.client.get(reverse('assignment_detail', args=[quiz.data['id']]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertIn('diagram.png', response.data['questions'][0]['attachment'])

	def test_file_submission_can_be_graded_on_ten_point_scale(self):
		assignment = Assignment.objects.create(
			course=self.course, title='Upload project', assignment_type='file',
		)
		Enrollment.objects.create(student=self.learner, course=self.course)
		self.client.force_authenticate(self.learner)
		with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
			response = self.client.post(
				reverse('submit_assignment', args=[assignment.pk]),
				{'file': SimpleUploadedFile('work.txt', b'assignment answer')},
				format='multipart',
			)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED)
		submission = Submission.objects.get(pk=response.data['id'])

		self.client.force_authenticate(self.instructor)
		response = self.client.patch(
			reverse('grade_submission', args=[submission.pk]) + '?type=assignment',
			{'score': 8.5, 'feedback': 'Good work'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		submission.refresh_from_db()
		self.assertEqual(submission.score, 8.5)
		self.assertEqual(submission.feedback, 'Good work')
		self.assertTrue(Notification.objects.filter(user=self.learner, course=self.course).exists())


class PracticeApiTests(APITestCase):
	def setUp(self):
		self.instructor = User.objects.create_user(
			username='practice-instructor', password='test-password', role='instructor'
		)
		self.learner = User.objects.create_user(
			username='practice-learner', password='test-password', role='learner'
		)
		self.outsider = User.objects.create_user(
			username='practice-outsider', password='test-password', role='learner'
		)
		self.course = Course.objects.create(
			title='Practice course', description='Typing and stroke',
			instructor=self.instructor, is_published=True,
		)
		Enrollment.objects.create(student=self.learner, course=self.course)

	def test_instructor_adds_item_and_learner_retries_until_correct(self):
		self.client.force_authenticate(self.instructor)
		response = self.client.post(
			reverse('course_vocabulary', args=[self.course.pk]),
			{'word': 'こんにちは', 'meaning': 'xin chào', 'romaji': 'konnichiwa', 'kind': 'typing'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED)
		vocabulary = Vocabulary.objects.get(pk=response.data['id'])

		self.client.force_authenticate(self.outsider)
		response = self.client.post(
			reverse('practice_attempt', args=[vocabulary.pk]),
			{'answer': 'こんにちは'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

		self.client.force_authenticate(self.learner)
		response = self.client.post(
			reverse('practice_attempt', args=[vocabulary.pk]),
			{'answer': 'sai'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED)
		self.assertFalse(response.data['is_correct'])
		response = self.client.post(
			reverse('practice_attempt', args=[vocabulary.pk]),
			{'answer': 'konnichiwa'},
			format='json',
		)
		self.assertTrue(response.data['is_correct'])
		self.assertEqual(response.data['attempt_count'], 2)
		self.assertEqual(PracticeLog.objects.filter(student=self.learner, vocabulary=vocabulary).count(), 2)
		self.assertTrue(LearningEvent.objects.filter(
			actor=self.learner, course=self.course, event_type='practice_attempt',
		).exists())

	def test_other_instructor_cannot_add_vocabulary(self):
		other = User.objects.create_user(
			username='practice-other', password='test-password', role='instructor'
		)
		self.client.force_authenticate(other)
		response = self.client.post(
			reverse('course_vocabulary', args=[self.course.pk]),
			{'word': '日', 'kind': 'stroke'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

	def test_four_forms_schedule_and_hide_the_choice_answer(self):
		self.client.force_authenticate(self.instructor)
		choice = self.client.post(
			reverse('course_vocabulary', args=[self.course.pk]),
			{
				'kind': 'choice',
				'prompt': 'Từ nào nghĩa là xin chào?',
				'word': 'Hello',
				'options': ['Hello', 'Goodbye', 'Please'],
			},
			format='json',
		)
		self.assertEqual(choice.status_code, status.HTTP_201_CREATED)
		self.assertEqual(choice.data['word'], 'Hello')
		theory = self.client.post(
			reverse('course_vocabulary', args=[self.course.pk]),
			{'kind': 'theory', 'prompt': '2 + 2 bằng mấy?', 'word': '4'},
			format='json',
		)
		self.assertEqual(theory.status_code, status.HTTP_201_CREATED)
		stroke = self.client.post(
			reverse('course_vocabulary', args=[self.course.pk]),
			{'kind': 'stroke', 'word': '日'},
			format='json',
		)
		self.assertEqual(stroke.status_code, status.HTTP_201_CREATED)

		self.client.force_authenticate(self.learner)
		visible = self.client.get(reverse('course_vocabulary', args=[self.course.pk]))
		choice_row = next(row for row in visible.data if row['id'] == choice.data['id'])
		self.assertNotIn('word', choice_row)
		self.assertEqual(choice_row['options'], ['Hello', 'Goodbye', 'Please'])

		wrong = self.client.post(
			reverse('practice_attempt', args=[choice.data['id']]),
			{'answer': 'Goodbye'},
			format='json',
		)
		self.assertFalse(wrong.data['is_correct'])
		self.assertNotIn('word', wrong.data)
		self.assertEqual(wrong.data['interval_days'], 1)
		missed = PracticeSchedule.objects.get(student=self.learner, vocabulary_id=choice.data['id'])
		self.assertLessEqual(missed.due_at, timezone.now())

		right = self.client.post(
			reverse('practice_attempt', args=[theory.data['id']]),
			{'answer': '4'},
			format='json',
		)
		self.assertTrue(right.data['is_correct'])
		self.assertEqual(right.data['interval_days'], 1)
		drawn = self.client.post(
			reverse('practice_attempt', args=[stroke.data['id']]),
			{'answer': '日'},
			format='json',
		)
		self.assertTrue(drawn.data['is_correct'])

		nxt = self.client.get(reverse('practice_next', args=[self.course.pk]))
		self.assertEqual(nxt.data['reason'], 'due')
		self.assertEqual(nxt.data['item']['id'], choice.data['id'])
		self.assertNotIn('word', nxt.data['item'])

	def test_practice_bank_csv_adds_word_and_meaning(self):
		self.client.force_authenticate(self.instructor)
		response = self.client.post(
			reverse('course_vocabulary_import', args=[self.course.pk]),
			{'csv': 'word,meaning,romaji\nhello,xin chào,\n,thiếu từ,\ngoodbye,tạm biệt,\n'},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
		self.assertEqual(response.data['added'], 2)
		self.assertTrue(response.data['errors'])
		words = set(Vocabulary.objects.filter(course=self.course).values_list('word', flat=True))
		self.assertIn('hello', words)
		self.assertIn('goodbye', words)

	def test_next_item_uses_retention_when_nothing_is_due(self):
		strong = Vocabulary.objects.create(course=self.course, word='strong', kind='typing')
		weak = Vocabulary.objects.create(course=self.course, word='weak', kind='typing')
		now = timezone.now()
		for item, when in ((strong, now), (weak, now - timedelta(days=7))):
			for _index in range(5):
				log = PracticeLog.objects.create(student=self.learner, vocabulary=item, is_correct=True)
				PracticeLog.objects.filter(pk=log.pk).update(attempt_date=when)
			PracticeSchedule.objects.create(
				student=self.learner, vocabulary=item, due_at=now + timedelta(days=30), interval_days=7,
			)
		self.client.force_authenticate(self.learner)
		response = self.client.get(reverse('practice_next', args=[self.course.pk]))
		self.assertEqual(response.data['reason'], 'retention')
		self.assertEqual(response.data['item']['id'], weak.pk)

	def test_only_marked_exam_questions_enter_the_review_queue(self):
		self.client.force_authenticate(self.instructor)
		created = self.client.post(
			reverse('course_assignments', args=[self.course.pk]),
			{
				'title': 'Kiểm tra',
				'description': 'Giữ điểm và hạn nộp.',
				'assignment_type': 'quiz',
				'deadline': (timezone.now() + timedelta(days=3)).isoformat(),
				'questions': [
					{
						'content': 'Câu được ôn',
						'option_a': 'A1', 'option_b': 'B1', 'option_c': 'C1', 'option_d': 'D1',
						'correct_option': 'A', 'add_to_review': True,
					},
					{
						'content': 'Câu không ôn',
						'option_a': 'A2', 'option_b': 'B2', 'option_c': 'C2', 'option_d': 'D2',
						'correct_option': 'B', 'add_to_review': False,
					},
				],
			},
			format='json',
		)
		self.assertEqual(created.status_code, status.HTTP_201_CREATED)
		self.assertEqual(Assignment.objects.get(pk=created.data['id']).deadline.date(), (timezone.now() + timedelta(days=3)).date())
		queued = Vocabulary.objects.filter(course=self.course, in_queue=True, source_question__isnull=False)
		self.assertEqual(queued.count(), 1)
		self.assertEqual(queued.get().prompt, 'Câu được ôn')
		self.assertEqual(queued.get().word, 'A1')
		self.assertEqual(queued.get().kind, 'choice')

class AdvancedComponentsApiTests(APITestCase):
	def setUp(self):
		self.instructor = User.objects.create_user(
			username='advanced-instructor', password='test-password', role='instructor',
		)
		self.other_instructor = User.objects.create_user(
			username='other-advanced-instructor', password='test-password', role='instructor',
		)
		self.learner = User.objects.create_user(
			username='advanced-learner', password='test-password', role='learner',
		)
		self.course = Course.objects.create(
			title='Advanced components course',
			description='Test course',
			instructor=self.instructor,
			is_published=True,
		)
		self.module = Module.objects.create(course=self.course, title='Practice module')
		self.lesson = Lesson.objects.create(module=self.module, title='Lesson one')
		self.lesson_two = Lesson.objects.create(module=self.module, title='Lesson two')
		self.enrollment = Enrollment.objects.create(student=self.learner, course=self.course)

	def test_analytics_explains_risk_and_limits_dashboard_to_course_owner(self):
		Enrollment.objects.filter(pk=self.enrollment.pk).update(
			enrolled_at=timezone.now() - timedelta(days=18),
		)
		progress = LessonProgress.objects.create(
			student=self.learner,
			lesson=self.lesson,
			is_completed=True,
		)
		LessonProgress.objects.filter(pk=progress.pk).update(
			updated_at=timezone.now() - timedelta(days=1),
		)
		for index, score in enumerate((3, 4)):
			assignment = Assignment.objects.create(
				course=self.course,
				title=f'Risk quiz {index + 1}',
				assignment_type='quiz',
			)
			submitted_at = timezone.now() - timedelta(days=3 - index)
			submission = Submission.objects.create(
				assignment=assignment,
				student=self.learner,
				score=score,
			)
			Submission.objects.filter(pk=submission.pk).update(submitted_at=submitted_at)
			LearningEvent.objects.create(
				actor=self.learner,
				course=self.course,
				assignment=assignment,
				event_type=LearningEvent.QUIZ_SUBMITTED,
				payload={'score': score, 'assignment_id': assignment.id},
				occurred_at=submitted_at,
			)
		activity = LearningActivity.objects.create(
			course=self.course,
			module=self.module,
			created_by=self.instructor,
			title='Short quiz',
			activity_type=LearningActivity.QUIZ,
			is_published=True,
		)
		LearningActivityAttempt.objects.create(
			activity=activity,
			student=self.learner,
			score=2,
			completed_items=1,
			total_items=1,
		)

		self.client.force_authenticate(self.instructor)
		response = self.client.get(reverse('course_analytics', args=[self.course.pk]))
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertEqual(response.data['enrolled_count'], 1)
		row = response.data['students'][0]
		self.assertNotIn('consecutive_quiz_failures', [reason['code'] for reason in row['reasons']])
		self.assertEqual(row['quiz_count'], 2)
		self.assertEqual(row['consecutive_low_quizzes'], 2)
		self.assertIn('risk_parts', row)
		self.assertEqual(len(response.data['weekly_progress']), 8)
		self.assertAlmostEqual(response.data['weekly_progress'][-1]['mean_quiz_score'], 3.5)

		self.client.force_authenticate(self.other_instructor)
		self.assertEqual(
			self.client.get(reverse('course_analytics', args=[self.course.pk])).status_code,
			status.HTTP_403_FORBIDDEN,
		)

	def test_low_completion_is_not_marked_on_track(self):
		Lesson.objects.create(module=self.module, title='Lesson three')
		Enrollment.objects.filter(pk=self.enrollment.pk).update(
			enrolled_at=timezone.now() - timedelta(days=14),
		)
		progress = LessonProgress.objects.create(
			student=self.learner, lesson=self.lesson, is_completed=True,
		)
		LessonProgress.objects.filter(pk=progress.pk).update(updated_at=timezone.now())
		self.client.force_authenticate(self.instructor)
		response = self.client.get(reverse('course_analytics', args=[self.course.pk]))
		row = response.data['students'][0]
		self.assertIn('low_completion_after_two_weeks', [reason['code'] for reason in row['reasons']])
		self.assertEqual(row['risk_level'], 'at_risk')

	def test_page_update_does_not_move_completion_time(self):
		self.client.force_authenticate(self.learner)
		url = reverse('lesson_progress_update', args=[self.lesson.pk])
		self.client.post(url, {'is_completed': True, 'last_page': 1}, format='json')
		progress = LessonProgress.objects.get(student=self.learner, lesson=self.lesson)
		original = progress.completed_at
		self.assertIsNotNone(original)
		self.client.post(url, {'is_completed': True, 'last_page': 2}, format='json')
		progress.refresh_from_db()
		self.assertEqual(progress.completed_at, original)
		self.assertEqual(progress.last_page, 2)
	def test_instructor_intervention_notifies_at_risk_student_once_per_24_hours(self):
		Enrollment.objects.filter(pk=self.enrollment.pk).update(
			enrolled_at=timezone.now() - timedelta(days=18),
		)
		for lesson in (self.lesson, self.lesson_two):
			lesson_progress = LessonProgress.objects.create(
				student=self.learner,
				lesson=lesson,
				is_completed=False,
			)
			LessonProgress.objects.filter(pk=lesson_progress.pk).update(
				updated_at=timezone.now() - timedelta(days=10),
			)

		self.client.force_authenticate(self.instructor)
		url = reverse('course_intervention', args=[self.course.pk])
		first = self.client.post(url, {'student_id': self.learner.pk, 'action': 'notify'}, format='json')
		self.assertEqual(first.status_code, status.HTTP_201_CREATED)
		self.assertFalse(first.data['deduplicated'])
		notification = Notification.objects.get(pk=first.data['notification_id'])
		self.assertEqual(notification.target_url, f'/courses/{self.course.pk}')
		second = self.client.post(url, {'student_id': self.learner.pk, 'action': 'notify'}, format='json')
		self.assertEqual(second.status_code, status.HTTP_200_OK)
		self.assertTrue(second.data['deduplicated'])
		self.assertEqual(Intervention.objects.filter(course=self.course).count(), 1)

	def test_activity_creation_visibility_scoring_and_enrollment_permissions(self):
		self.client.force_authenticate(self.instructor)
		response = self.client.post(
			reverse('course_learning_activities', args=[self.course.pk]),
			{
				'title': 'Vocabulary check',
				'description': 'Practice short answers',
				'activity_type': 'vocabulary',
				'is_published': True,
				'items': [
					{'prompt': 'Type hello', 'answer': 'Hello'},
					{'prompt': 'Type goodbye', 'answer': 'Goodbye'},
				],
			},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
		activity_id = response.data['id']
		self.assertEqual(response.data['items'][0]['answer'], 'Hello')
		self.assertEqual(
			[question['order'] for question in response.data['items']],
			[1, 2],
		)
		updated = self.client.patch(
			reverse('learning_activity_detail', args=[activity_id]),
			{
				'items': [
					{'prompt': 'Type goodbye', 'answer': 'Goodbye'},
					{'prompt': 'Type hello', 'answer': 'Hello'},
				],
			},
			format='json',
		)
		self.assertEqual(updated.status_code, status.HTTP_200_OK, updated.data)
		self.assertEqual(
			[question['order'] for question in updated.data['items']],
			[1, 2],
		)

		self.client.force_authenticate(self.learner)
		activity = self.client.get(reverse('learning_activity_detail', args=[activity_id]))
		self.assertEqual(activity.status_code, status.HTTP_200_OK)
		self.assertNotIn('answer', activity.data['items'][0])
		attempt = self.client.post(
			reverse('learning_activity_attempt', args=[activity_id]),
			{'responses': [
				{'item_id': activity.data['items'][0]['id'], 'answer': ' goodbye '},
				{'item_id': activity.data['items'][1]['id'], 'answer': 'wrong'},
			]},
			format='json',
		)
		self.assertEqual(attempt.status_code, status.HTTP_201_CREATED, attempt.data)
		self.assertEqual(attempt.data['score'], 5.0)
		self.assertEqual(attempt.data['completed_items'], 2)
		self.assertEqual(LearningEvent.objects.filter(
			actor=self.learner,
			event_type=LearningEvent.ACTIVITY_SUBMITTED,
		).count(), 1)

		unenrolled = User.objects.create_user(
			username='unenrolled-learner', password='test-password', role='learner',
		)
		self.client.force_authenticate(unenrolled)
		self.assertEqual(
			self.client.get(reverse('learning_activity_detail', args=[activity_id])).status_code,
			status.HTTP_403_FORBIDDEN,
		)

	def test_published_course_outline_hides_other_instructors_drafts(self):
		published_assignment = Assignment.objects.create(
			course=self.course,
			module=self.module,
			title='Published assignment',
			assignment_type='quiz',
			is_published=True,
		)
		draft_assignment = Assignment.objects.create(
			course=self.course,
			module=self.module,
			title='Private draft assignment',
			assignment_type='quiz',
			is_published=False,
		)
		published = LearningActivity.objects.create(
			course=self.course,
			module=self.module,
			created_by=self.instructor,
			title='Published activity',
			activity_type=LearningActivity.QUIZ,
			is_published=True,
		)
		draft = LearningActivity.objects.create(
			course=self.course,
			module=self.module,
			created_by=self.instructor,
			title='Private draft activity',
			activity_type=LearningActivity.QUIZ,
			is_published=False,
		)
		self.client.force_authenticate(self.other_instructor)
		response = self.client.get(reverse('course_detail', args=[self.course.pk]))

		self.assertEqual(response.status_code, status.HTTP_200_OK)
		outline = response.data['modules'][0]
		self.assertEqual([item['id'] for item in outline['assignments']], [published_assignment.pk])
		self.assertNotIn(draft_assignment.pk, [item['id'] for item in outline['assignments']])
		self.assertEqual([item['id'] for item in outline['activities']], [published.pk])
		self.assertNotIn(draft.pk, [item['id'] for item in outline['activities']])

	def test_writing_activity_records_strokes_without_claiming_automatic_accuracy(self):
		self.client.force_authenticate(self.instructor)
		response = self.client.post(
			reverse('course_learning_activities', args=[self.course.pk]),
			{
				'title': 'Write あ',
				'activity_type': 'writing',
				'is_published': True,
				'items': [{'prompt': 'Practice the character', 'answer': 'あ'}],
			},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
		activity_id = response.data['id']

		self.client.force_authenticate(self.learner)
		detail = self.client.get(reverse('learning_activity_detail', args=[activity_id]))
		self.assertEqual(detail.data['items'][0]['target'], 'あ')
		attempt = self.client.post(
			reverse('learning_activity_attempt', args=[activity_id]),
			{'responses': [{
				'item_id': detail.data['items'][0]['id'],
				'strokes': [[[0.1, 0.1], [0.5, 0.5], [0.9, 0.8]]],
			}]},
			format='json',
		)
		self.assertEqual(attempt.status_code, status.HTTP_201_CREATED, attempt.data)
		self.assertIsNone(attempt.data['score'])
		self.assertEqual(attempt.data['completed_items'], 1)
		self.assertEqual(
			LearningActivityAttempt.objects.get(pk=attempt.data['id']).responses[0]['strokes'][0],
			[[0.1, 0.1], [0.5, 0.5], [0.9, 0.8]],
		)

	def test_bank_import_draws_unseen_items_and_keeps_history(self):
		from unittest.mock import patch

		self.client.force_authenticate(self.instructor)
		created = self.client.post(
			reverse('course_learning_activities', args=[self.course.pk]),
			{
				'title': 'Word bank',
				'activity_type': 'vocabulary',
				'session_size': 1,
				'is_published': True,
				'items': [
					{'prompt': 'lời chào', 'answer': 'hello'},
					{'prompt': 'tạm biệt', 'answer': 'goodbye'},
				],
			},
			format='json',
		)
		self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
		activity_id = created.data['id']
		imported = self.client.post(
			reverse('learning_activity_import', args=[activity_id]),
			{'csv': 'prompt,answer,options\nlớp học,classroom,\nSai dòng,,\n'},
			format='json',
		)
		self.assertEqual(imported.status_code, status.HTTP_200_OK, imported.data)
		self.assertEqual(imported.data['added'], 1)
		self.assertTrue(imported.data['errors'])

		self.client.force_authenticate(self.learner)
		with patch('lms_core.services.activities.random.shuffle', lambda values: None), \
			patch('lms_core.services.activities.random.choice', return_value='word_to_meaning'):
			first = self.client.post(reverse('learning_activity_session', args=[activity_id]))
		self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
		self.assertEqual(len(first.data['items']), 1)
		self.assertEqual(first.data['items'][0]['direction'], 'word_to_meaning')
		self.assertEqual(first.data['items'][0]['stimulus'], 'hello')
		submitted = self.client.post(
			reverse('learning_activity_attempt', args=[activity_id]),
			{
				'attempt_id': first.data['attempt_id'],
				'responses': [{'item_id': first.data['items'][0]['id'], 'answer': 'lời chào'}],
			},
			format='json',
		)
		self.assertEqual(submitted.status_code, status.HTTP_201_CREATED, submitted.data)
		self.assertEqual(submitted.data['score'], 10.0)
		history = self.client.get(reverse('learning_activity_attempt', args=[activity_id]))
		self.assertEqual(len(history.data), 1)
		detail = self.client.get(reverse(
			'learning_activity_attempt_detail',
			args=[activity_id, submitted.data['id']],
		))
		self.assertEqual(detail.status_code, status.HTTP_200_OK)
		self.assertEqual(detail.data['results'][0]['target'], 'lời chào')

		with patch('lms_core.services.activities.random.shuffle', lambda values: None), \
			patch('lms_core.services.activities.random.choice', return_value='meaning_to_word'):
			second = self.client.post(reverse('learning_activity_session', args=[activity_id]))
		self.assertNotEqual(second.data['items'][0]['stimulus'], 'hello')


class LearnerStudyFlowEndToEndTests(APITestCase):
	"""One learner journey through the public API: enrol, study, sit a quiz, read the score."""

	password = 'test-password'

	def setUp(self):
		self.instructor = User.objects.create_user(
			username='flow-instructor', password=self.password, role='instructor',
		)
		self.learner = User.objects.create_user(
			username='flow-learner', email='flow-learner@example.com',
			password=self.password, role='learner',
		)

	def authenticate(self, username):
		response = self.client.post(
			reverse('token_obtain_pair'),
			{'username': username, 'password': self.password},
			format='json',
		)
		self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
		self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {response.data["access"]}')

	def test_learner_enrols_studies_submits_quiz_and_reads_score(self):
		self.authenticate(self.instructor.username)
		course = self.client.post(
			reverse('course_list_create'),
			{
				'title': 'End-to-end study course',
				'description': 'A published course used by the main learner flow.',
				'is_published': True,
			},
			format='json',
		)
		self.assertEqual(course.status_code, status.HTTP_201_CREATED, course.data)
		course_id = course.data['id']
		module = self.client.post(
			reverse('module_create'),
			{'course': course_id, 'title': 'Chapter 1', 'order': 1},
			format='json',
		)
		self.assertEqual(module.status_code, status.HTTP_201_CREATED, module.data)
		lesson = self.client.post(
			reverse('lesson_create'),
			{
				'module': module.data['id'],
				'title': 'Greetings',
				'lesson_type': 'text',
				'content': 'Hello is used to greet someone.',
				'order': 1,
				'notify_students': 'false',
			},
			format='json',
		)
		self.assertEqual(lesson.status_code, status.HTTP_201_CREATED, lesson.data)
		quiz = self.client.post(
			reverse('course_assignments', args=[course_id]),
			{
				'title': 'Greetings quiz',
				'assignment_type': 'quiz',
				'time_limit_minutes': 10,
				'questions': [
					{
						'content': 'Which word is a greeting?',
						'option_a': 'Goodbye', 'option_b': 'Hello',
						'option_c': 'Thanks', 'option_d': 'Please',
						'correct_option': 'B',
					},
					{
						'content': 'Which reply accepts thanks?',
						'option_a': 'You are welcome', 'option_b': 'Yesterday',
						'option_c': 'Never', 'option_d': 'Empty',
						'correct_option': 'A',
					},
				],
			},
			format='json',
		)
		self.assertEqual(quiz.status_code, status.HTTP_201_CREATED, quiz.data)
		questions = {item['content']: item['id'] for item in quiz.data['questions']}
		assignment_id = quiz.data['id']
		lesson_id = lesson.data['id']

		self.authenticate(self.learner.username)
		catalogue = self.client.get(reverse('course_list_create'), {'search': 'End-to-end study course'})
		self.assertEqual(catalogue.status_code, status.HTTP_200_OK)
		self.assertIn(course_id, [item['id'] for item in catalogue.data['results']])

		blocked_progress = self.client.post(
			reverse('lesson_progress_update', args=[lesson_id]),
			{'is_completed': True},
			format='json',
		)
		self.assertEqual(blocked_progress.status_code, status.HTTP_403_FORBIDDEN)
		blocked_quiz = self.client.post(
			reverse('submit_assignment', args=[assignment_id]),
			{'answers': {}},
			format='json',
		)
		self.assertEqual(blocked_quiz.status_code, status.HTTP_403_FORBIDDEN)

		enrolled = self.client.post(
			reverse('enrollment_list_create'),
			{'course': course_id},
			format='json',
		)
		self.assertEqual(enrolled.status_code, status.HTTP_201_CREATED, enrolled.data)
		my_courses = self.client.get(reverse('enrollment_list_create'))
		self.assertEqual(my_courses.data[0]['course'], course_id)

		lesson_detail = self.client.get(reverse('lesson_detail', args=[lesson_id]))
		self.assertEqual(lesson_detail.status_code, status.HTTP_200_OK)
		self.assertEqual(lesson_detail.data['content'], 'Hello is used to greet someone.')
		progress = self.client.post(
			reverse('lesson_progress_update', args=[lesson_id]),
			{'last_page': 1, 'is_completed': True},
			format='json',
		)
		self.assertEqual(progress.status_code, status.HTTP_200_OK)
		self.assertTrue(progress.data['is_completed'])
		saved_progress = self.client.get(reverse('student_course_progress', args=[course_id]))
		self.assertEqual(saved_progress.status_code, status.HTTP_200_OK)
		self.assertTrue(saved_progress.data[0]['is_completed'])
		self.assertEqual(saved_progress.data[0]['last_page'], 1)

		started = self.client.post(reverse('assignment_attempt_start', args=[assignment_id]), format='json')
		self.assertEqual(started.status_code, status.HTTP_201_CREATED, started.data)
		submitted = self.client.post(
			reverse('submit_assignment', args=[assignment_id]),
			{
				'submission_id': started.data['id'],
				'answers': {
					str(questions['Which word is a greeting?']): 'B',
					str(questions['Which reply accepts thanks?']): 'C',
				},
			},
			format='json',
		)
		self.assertEqual(submitted.status_code, status.HTTP_200_OK, submitted.data)
		self.assertEqual(submitted.data['score'], 5)
		self.assertEqual(submitted.data['correct_count'], 1)

		history = self.client.get(reverse('assignment_submissions', args=[assignment_id]))
		self.assertEqual(history.status_code, status.HTTP_200_OK)
		self.assertEqual(history.data[0]['score'], 5)
		review = self.client.get(reverse(
			'assignment_submission_review',
			args=[assignment_id, submitted.data['id']],
		))
		self.assertEqual(review.status_code, status.HTTP_200_OK)
		self.assertEqual(review.data['score'], 5)
		summary = self.client.get(reverse('profile_summary'))
		self.assertEqual(summary.status_code, status.HTTP_200_OK)
		self.assertEqual(summary.data['courses'][0]['grades'][0]['score'], 5)