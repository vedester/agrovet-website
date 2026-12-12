# from rest_framework import status
# from rest_framework.generics import RetrieveAPIView
# from rest_framework.response import Response
# from rest_framework.throttling import ScopedRateThrottle
# from rest_framework.views import APIView
# from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

# from apps.core.permissions import IsStaffUser

# from .serializers import LoginSerializer, LogoutSerializer, UserSerializer


# class LoginView(TokenObtainPairView):
#     serializer_class = LoginSerializer
#     throttle_classes = [ScopedRateThrottle]
#     throttle_scope = "login"


# class RefreshView(TokenRefreshView):
#     throttle_classes = [ScopedRateThrottle]
#     throttle_scope = "token_refresh"


# class LogoutView(APIView):
#     """Blacklists the supplied refresh token."""

#     def post(self, request):
#         serializer = LogoutSerializer(data=request.data)
#         serializer.is_valid(raise_exception=True)
#         serializer.save()
#         return Response(status=status.HTTP_204_NO_CONTENT)


# class MeView(RetrieveAPIView):
#     serializer_class = UserSerializer
#     permission_classes = [IsStaffUser]

#     def get_object(self):
#         return self.request.user

from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework.generics import RetrieveAPIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.core.permissions import IsCustomerUser, IsStaffUser

from .serializers import (
    CustomerLoginSerializer,
    CustomerRegistrationSerializer,
    CustomerUserSerializer,
    LoginSerializer,
    LogoutSerializer,
    UserSerializer,
)


class LoginView(TokenObtainPairView):
    serializer_class = LoginSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"


class CustomerLoginView(TokenObtainPairView):
    serializer_class = CustomerLoginSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "customer_login"


class RegisterView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "customer_register"

    def post(self, request):
        serializer = CustomerRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        customer = serializer.save()

        return Response(
            CustomerUserSerializer(customer).data,
            status=status.HTTP_201_CREATED,
        )


class RefreshView(TokenRefreshView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "token_refresh"


class LogoutView(APIView):
    """Blacklists the supplied refresh token."""

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(RetrieveAPIView):
    serializer_class = UserSerializer
    permission_classes = [IsStaffUser]

    def get_object(self):
        return self.request.user


class CustomerMeView(RetrieveAPIView):
    serializer_class = CustomerUserSerializer
    permission_classes = [IsCustomerUser]

    def get_object(self):
        return self.request.user

class PhoneOTPRequestView(APIView):
    """Request an email OTP for phone-and-email order access."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "phone_otp_request"

    def post(self, request):
        from rest_framework import serializers

        from .phone_otp import request_phone_otp

        phone_number = request.data.get("phone_number", "")
        raw_email = request.data.get("email", "")

        if not isinstance(phone_number, str) or not phone_number.strip():
            return Response(
                {"detail": "Enter a valid Kenyan phone number and email address."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            email = serializers.EmailField(max_length=254).run_validation(
                raw_email
            )
            request_phone_otp(
                phone_number,
                email,
                ip_address=request.META.get("REMOTE_ADDR"),
            )
        except (ValueError, serializers.ValidationError):
            return Response(
                {"detail": "Enter a valid Kenyan phone number and email address."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "detail": (
                    "If an order matches the supplied phone number and email "
                    "address, a one-time code has been sent."
                )
            },
            status=status.HTTP_200_OK,
        )


class PhoneOTPVerifyView(APIView):
    """Verify an email OTP and issue a phone-and-email order session."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "phone_otp_verify"

    def post(self, request):
        import re

        from rest_framework import serializers

        from .phone_otp import InvalidPhoneOTP, verify_phone_otp

        phone_number = request.data.get("phone_number", "")
        raw_email = request.data.get("email", "")
        code = request.data.get("code", "")

        if (
            not isinstance(phone_number, str)
            or not isinstance(code, str)
            or not re.fullmatch(r"\\d{6}", code)
        ):
            return Response(
                {"detail": "The phone number, email or verification code is invalid."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            email = serializers.EmailField(max_length=254).run_validation(
                raw_email
            )
            token, normalized_phone = verify_phone_otp(
                phone_number,
                email,
                code,
            )
        except (ValueError, InvalidPhoneOTP, serializers.ValidationError):
            return Response(
                {"detail": "The phone number, email or verification code is invalid."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "session_token": token,
                "phone_number": normalized_phone,
                "expires_in": 30 * 24 * 60 * 60,
            },
            status=status.HTTP_200_OK,
        )


class PhoneOTPLogoutView(APIView):
    """Revoke the phone-only customer order session."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        from .phone_otp import revoke_phone_session

        revoke_phone_session(
            request.headers.get("X-Customer-Phone-Session", "")
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
