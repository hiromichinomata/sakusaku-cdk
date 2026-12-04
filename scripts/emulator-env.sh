# AWS CLI・CDK・SDK の接続先を AWS Emulator にする
# 使い方: source scripts/emulator-env.sh
E="$HOME/.aws/emulator/9297"
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_PROFILE
export AWS_ENDPOINT_URL=https://127.0.0.1:9297
export AWS_SHARED_CREDENTIALS_FILE="$E/emulator_credentials"
export AWS_CONFIG_FILE="$E/config"
export AWS_CA_BUNDLE="$E/ca.pem"
export NODE_EXTRA_CA_CERTS="$E/ca.pem"
export AWS_EC2_METADATA_DISABLED=true
export AWS_DISABLE_HOST_PREFIX_INJECTION=true
export AWS_REGION=us-east-1
export AWS_DEFAULT_REGION=us-east-1
export CURL_CA_BUNDLE="$E/ca.pem"
