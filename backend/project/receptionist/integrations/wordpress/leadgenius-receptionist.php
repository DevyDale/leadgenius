<?php
/**
 * Plugin Name: LeadGenius AI Receptionist
 * Description: Connect your website to LeadGenius without editing your theme or copying code.
 * Version: 2.0.0
 * Requires at least: 5.8
 * Requires PHP: 7.4
 * Author: LeadGenius
 */

if (!defined('ABSPATH')) { exit; }

// One generic copy of this plugin is used by every business - unlike the
// old per-business build, nothing business-specific is baked in here.
// Overridable in wp-config.php for local/staging testing.
if (!defined('LEADGENIUS_API_BASE')) { define('LEADGENIUS_API_BASE', 'https://app.leadgenius.example.com'); }

register_activation_hook(__FILE__, function () {
    delete_option('leadgenius_connection_error');
});

function leadgenius_connect_site($connection_id, $bootstrap) {
    if (!current_user_can('manage_options')) { return false; }
    $saved = get_option('leadgenius_connection', array());
    // Generate before the request, so a lost response can be retried safely.
    $package_digest = hash('sha256', $bootstrap);
    if (empty($saved['credential']) || ($saved['connection_id'] ?? '') !== $connection_id || ($saved['package_digest'] ?? '') !== $package_digest) {
        $saved = array('credential' => wp_generate_password(64, false, false), 'connection_id' => $connection_id, 'package_digest' => $package_digest);
    }
    update_option('leadgenius_connection', $saved, false);
    $response = wp_remote_post(untrailingslashit(LEADGENIUS_API_BASE) . '/api/receptionist/installations/' . rawurlencode($connection_id) . '/exchange/', array(
        'timeout' => 15, 'redirection' => 0,
        'headers' => array('Content-Type' => 'application/json'),
        'body' => wp_json_encode(array('bootstrap' => $bootstrap, 'credential' => $saved['credential'], 'site_url' => untrailingslashit(home_url()))),
    ));
    if (is_wp_error($response)) {
        update_option('leadgenius_connection_error', 'LeadGenius could not be reached. Check your connection and try again.', false);
        return false;
    }
    $data = json_decode(wp_remote_retrieve_body($response), true);
    if (wp_remote_retrieve_response_code($response) !== 200 || empty($data['connected'])) {
        $message = isset($data['detail']) && is_string($data['detail']) ? $data['detail'] : 'Could not connect. Click Connect to LeadGenius again from your LeadGenius dashboard.';
        update_option('leadgenius_connection_error', $message, false);
        return false;
    }
    $saved['connected'] = true;
    $saved['business_id'] = isset($data['business_id']) ? (int) $data['business_id'] : 0;
    update_option('leadgenius_connection', $saved, false);
    delete_option('leadgenius_connection_error');
    delete_transient('leadgenius_remote_connected');
    return true;
}

function leadgenius_disconnect_site() {
    $saved = get_option('leadgenius_connection', array());
    if (!empty($saved['credential']) && !empty($saved['connection_id'])) {
        $response = wp_remote_request(untrailingslashit(LEADGENIUS_API_BASE) . '/api/receptionist/installations/' . rawurlencode($saved['connection_id']) . '/plugin/', array(
            'method' => 'DELETE', 'timeout' => 10, 'redirection' => 0,
            'headers' => array('X-LeadGenius-Key' => $saved['credential']),
        ));
        if (is_wp_error($response) || !in_array(wp_remote_retrieve_response_code($response), array(200, 403, 404), true)) {
            update_option('leadgenius_connection_error', 'Widget disabled here. Open LeadGenius to finish disconnecting the account.', false);
        }
    }
    // Always remove local access, even if the server is unavailable.
    delete_option('leadgenius_connection');
    delete_transient('leadgenius_remote_connected');
}
register_deactivation_hook(__FILE__, 'leadgenius_disconnect_site');

function leadgenius_is_connected() {
    $saved = get_option('leadgenius_connection', array());
    if (empty($saved['connected']) || empty($saved['credential']) || empty($saved['connection_id'])) { return false; }
    $cached = get_transient('leadgenius_remote_connected');
    if ($cached !== false) { return $cached === 'yes'; }
    $response = wp_remote_get(untrailingslashit(LEADGENIUS_API_BASE) . '/api/receptionist/installations/' . rawurlencode($saved['connection_id']) . '/plugin/', array(
        'timeout' => 3, 'redirection' => 0, 'headers' => array('X-LeadGenius-Key' => $saved['credential']),
    ));
    if (is_wp_error($response)) { return false; }
    $data = json_decode(wp_remote_retrieve_body($response), true);
    $connected = wp_remote_retrieve_response_code($response) === 200 && !empty($data['connected']);
    set_transient('leadgenius_remote_connected', $connected ? 'yes' : 'no', 60);
    return $connected;
}

add_action('wp_footer', function () {
    if (!leadgenius_is_connected()) { return; }
    $saved = get_option('leadgenius_connection', array());
    if (empty($saved['business_id']) || empty($saved['connection_id'])) { return; }
    printf('<script src="%s" data-business-id="%s" data-api-base="%s" data-connection-id="%s" async></script>',
        esc_url(untrailingslashit(LEADGENIUS_API_BASE) . '/static/js/leadgenius-widget.js'),
        esc_attr((string) $saved['business_id']), esc_url(untrailingslashit(LEADGENIUS_API_BASE)), esc_attr($saved['connection_id']));
});

add_action('admin_menu', function () {
    add_options_page('LeadGenius', 'LeadGenius', 'manage_options', 'leadgenius', 'leadgenius_settings_page');
});

function leadgenius_settings_page() {
    if (!current_user_can('manage_options')) { return; }

    // Returning from LeadGenius after the owner approved the connection
    // there (see the "Connect to LeadGenius" link below) - this is the
    // pairing handshake's second half, completing what exchange_connection
    // needs on this site's side.
    if (!empty($_GET['leadgenius_connect_id']) && !empty($_GET['leadgenius_bootstrap']) && !empty($_GET['leadgenius_state'])) {
        $connect_id = sanitize_text_field(wp_unslash($_GET['leadgenius_connect_id']));
        $bootstrap = sanitize_text_field(wp_unslash($_GET['leadgenius_bootstrap']));
        if (wp_verify_nonce(sanitize_text_field(wp_unslash($_GET['leadgenius_state'])), 'leadgenius_connect')) {
            leadgenius_connect_site($connect_id, $bootstrap);
        } else {
            update_option('leadgenius_connection_error', 'That connection link expired or was invalid. Click Connect to LeadGenius and try again.', false);
        }
        // Strip the one-time secret out of the URL/browser history before rendering anything.
        wp_safe_redirect(admin_url('options-general.php?page=leadgenius'));
        exit;
    }

    if ($_SERVER['REQUEST_METHOD'] === 'POST' && isset($_POST['disconnect'])) {
        check_admin_referer('leadgenius_manage_connection');
        leadgenius_disconnect_site();
    }

    $connected = leadgenius_is_connected();
    echo '<div class="wrap"><h1>LeadGenius AI Receptionist</h1>';
    $error = get_option('leadgenius_connection_error', '');
    if ($error) { echo '<div class="notice notice-warning"><p>' . esc_html($error) . '</p></div>'; }

    if ($connected) {
        echo '<p>Your website is connected. Finish reviewing and activating your receptionist in LeadGenius.</p>';
        echo '<form method="post">';
        wp_nonce_field('leadgenius_manage_connection');
        submit_button('Disconnect website', 'secondary', 'disconnect');
        echo '</form>';
    } else {
        $connect_url = untrailingslashit(LEADGENIUS_API_BASE) . '/receptionist.html?connect_wordpress=1'
            . '&site_url=' . rawurlencode(untrailingslashit(home_url()))
            . '&return_url=' . rawurlencode(admin_url('options-general.php?page=leadgenius'))
            . '&state=' . rawurlencode(wp_create_nonce('leadgenius_connect'));
        echo '<p>Connect your website to your LeadGenius account. No theme editing is needed.</p>';
        echo '<p><a class="button button-primary" href="' . esc_url($connect_url) . '">Connect to LeadGenius</a></p>';
    }
    echo '</div>';
}

add_action('admin_notices', function () {
    if (!current_user_can('manage_options')) { return; }
    $error = get_option('leadgenius_connection_error', '');
    if ($error) {
        echo '<div class="notice notice-warning"><p>LeadGenius: ' . esc_html($error) . ' <a href="' . esc_url(admin_url('options-general.php?page=leadgenius')) . '">Connection settings</a></p></div>';
    }
});
