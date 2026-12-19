from django.contrib import admin
from django.urls import path, include
from django.contrib.auth import views as auth_views
from django.views.generic import TemplateView
from django.urls import reverse_lazy
from django.http import JsonResponse
from django.conf import settings
from django.conf.urls.static import static
from app.telegram_webhook import telegram_webhook

def health_check(request):
    return JsonResponse({"status": "healthy", "service": "gestionale-agenzia"})

def simple_test(request):
    return JsonResponse({"test": "ok", "django": "working"})

urlpatterns = [
    path('health/', health_check, name='health_check'),
    path('test/', simple_test, name='simple_test'),
    path('telegram/webhook/<str:secret>/', telegram_webhook, name='telegram_webhook'),
    path('admin/', admin.site.urls),
    # 19/12/2026: sezione valuebet disattivata. L'ingresso /valuebet/api/ricevi/ teneva appeso l'unico worker
    # gunicorn (--workers 1 --timeout 120) e mandava giù tutto il gestionale in crash-loop ("upstream error").
    # Per riattivarla: togliere il commento qui sotto (e verificare la robustezza del worker, vedi nixpacks.toml).
    # path('valuebet/', include('valuebet.urls')),
    path('accounts/login/', auth_views.LoginView.as_view(template_name='app/login.html'), name='login'),
    path('accounts/logout/', auth_views.LogoutView.as_view(next_page='logout_complete'), name='logout'),
    path('logout/complete/', TemplateView.as_view(template_name='app/logout.html'), name='logout_complete'),
    path('', include('app.urls')),
]

# Serve static files in development
if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.BASE_DIR / 'static')