"""
URL configuration for mysite project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path
from django.contrib.auth import views as auth_views
from django.views.generic import RedirectView

from infra import exports, views

urlpatterns = [
    path("", RedirectView.as_view(url="calendar/", permanent=False)),
    path("login/", auth_views.LoginView.as_view(template_name="login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path('admin/', admin.site.urls),
    path("calendar/", views.calendar_page, name="calendar_page"),
    path("calendar/events/", views.calendar_events, name="calendar_events"),
    path("calendar/export/", exports.export_schedule, name="export_schedule"),
    path("calendar/export/all/", exports.export_scheduling_data, name="export_scheduling_data"),
    path("calendar/availability/", views.calendar_availability, name="calendar_availability"),
    path("calendar/register_patient/", views.register_patient, name="register_patient"),
    path("calendar/patient/<int:patient_id>/", views.patient_detail, name="patient_detail"),
    path("calendar/patients/", views.patient_list, name="patient_list"),
    path("calendar/patients/deactivate-without-course/", views.deactivate_patients_without_course, name="deactivate_patients_without_course"),
    path("calendar/patient/<int:patient_id>/deactivate/", views.deactivate_patient, name="deactivate_patient"),
    path("courses/start/", views.start_course, name="start_course"),
    path("courses/review/", views.review_course, name="review_course"),
    path("calendar/schedule/", views.schedule_management, name="schedule_management"),
    path("calendar/schedule/closures/<int:closure_id>/edit/", views.edit_closure, name="edit_closure"),
    path("calendar/schedule/closures/<int:closure_id>/remove/", views.delete_closure, name="delete_closure"),
    path("calendar/schedule/rooms/add/", views.add_room, name="add_room"),  # ADD ROOM
    path("courses/detail/<int:course_id>/", views.course_detail, name="course_detail"),
    path("courses/appointment/<int:appointment_index>/alternatives/", views.appointment_alternatives, name="appointment_alternatives"),
    path("courses/appointment/<int:appointment_index>/select/", views.select_window, name="select_window",),
    path("appointments/<int:appointment_id>/alternatives/", views.appointment_alternatives, name="reschedule_alternatives"),
    path("appointments/<int:appointment_id>/reschedule/confirm/", views.select_reschedule_window, name="select_reschedule_window"),
    path("appointments/<int:appointment_id>/", views.appointment_detail_page, name="appointment_detail_page"),
    path("appointments/<int:appointment_id>/reschedule/", views.reschedule_appointment_page, name="reschedule_appointment_page"),
    path("appointments/<int:appointment_id>/cascade/", views.start_cascade, name="start_cascade"),
    path("cascade/review/", views.review_cascade, name="review_cascade"),
    path("cascade/<int:cascade_index>/alternatives/", views.appointment_alternatives, name="cascade_alternatives"),
    path("cascade/<int:cascade_index>/select/", views.select_cascade_window, name="select_cascade_window"),
]
