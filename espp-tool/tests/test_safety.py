"""
Tests for Safety Guards
=======================

Critical tests to ensure safety guards work correctly.
These tests are essential for preventing accidental financial transactions.
"""

import pytest
from src.espp_tool.browser.safety import SafetyGuard, SafetyConfig
from src.espp_tool.exceptions import SafetyError


class TestSafetyGuard:
    """Test safety guard functionality."""
    
    @pytest.fixture
    def guard(self):
        """Create safety guard with default config."""
        return SafetyGuard()
    
    @pytest.fixture
    def strict_guard(self):
        """Create safety guard with strict config."""
        return SafetyGuard(SafetyConfig(
            read_only=True,
            max_navigations=5,
        ))
    
    def test_blocked_url_transact(self, guard):
        """Test that /transact URL is blocked."""
        with pytest.raises(SafetyError) as exc_info:
            guard.check_url("https://equateplus.com/transact/something")
        
        assert "blocked" in str(exc_info.value).lower()
    
    def test_blocked_url_transfer(self, guard):
        """Test that /transfer URL is blocked."""
        with pytest.raises(SafetyError):
            guard.check_url("https://equateplus.com/transfer/shares")
    
    def test_blocked_url_sell(self, guard):
        """Test that /sell URL is blocked."""
        with pytest.raises(SafetyError):
            guard.check_url("https://equateplus.com/sell/IBM")
    
    def test_blocked_url_trade(self, guard):
        """Test that /trade URL is blocked."""
        with pytest.raises(SafetyError):
            guard.check_url("https://equateplus.com/trade")
    
    def test_blocked_url_order(self, guard):
        """Test that /order URL is blocked."""
        with pytest.raises(SafetyError):
            guard.check_url("https://equateplus.com/order/new")
    
    def test_allowed_url_login(self, guard):
        """Test that login URL is allowed."""
        result = guard.check_url("https://equateplus.com/login")
        assert result is True
    
    def test_allowed_url_home(self, guard):
        """Test that home URL is allowed."""
        result = guard.check_url("https://equateplus.com/home")
        assert result is True
    
    def test_allowed_url_documents(self, guard):
        """Test that documents URL is allowed."""
        result = guard.check_url("https://equateplus.com/documents/tax")
        assert result is True
    
    def test_blocked_button_submit(self, guard):
        """Test that Submit button is blocked."""
        with pytest.raises(SafetyError):
            guard.check_button("Submit")
    
    def test_blocked_button_place_order(self, guard):
        """Test that Place Order button is blocked."""
        with pytest.raises(SafetyError):
            guard.check_button("Place Order")
    
    def test_blocked_button_confirm(self, guard):
        """Test that Confirm button is blocked."""
        with pytest.raises(SafetyError):
            guard.check_button("Confirm")
    
    def test_blocked_button_transfer(self, guard):
        """Test that Transfer button is blocked."""
        with pytest.raises(SafetyError):
            guard.check_button("Transfer")
    
    def test_blocked_button_case_insensitive(self, guard):
        """Test that button blocking is case insensitive."""
        with pytest.raises(SafetyError):
            guard.check_button("SUBMIT")
        
        with pytest.raises(SafetyError):
            guard.check_button("submit")
        
        with pytest.raises(SafetyError):
            guard.check_button("SuBmIt")
    
    def test_blocked_button_partial_match(self, guard):
        """Test that button blocking matches partial text."""
        with pytest.raises(SafetyError):
            guard.check_button("Click to Submit Now")
        
        with pytest.raises(SafetyError):
            guard.check_button("Confirm and Continue")
    
    def test_allowed_button_view(self, guard):
        """Test that View button is allowed."""
        result = guard.check_button("View Details")
        assert result is True
    
    def test_allowed_button_see_more(self, guard):
        """Test that See More button is allowed."""
        result = guard.check_button("See More")
        assert result is True
    
    def test_navigation_limit(self, strict_guard):
        """Test navigation limit enforcement."""
        # Should allow up to 5 navigations
        for i in range(5):
            strict_guard.check_navigation_limit()
        
        # 6th should fail
        with pytest.raises(SafetyError):
            strict_guard.check_navigation_limit()
    
    def test_read_only_mode_blocks_write(self, guard):
        """Test that read-only mode blocks write actions."""
        with pytest.raises(SafetyError):
            guard.check_read_only("submit order")
        
        with pytest.raises(SafetyError):
            guard.check_read_only("transfer shares")
        
        with pytest.raises(SafetyError):
            guard.check_read_only("sell stock")
    
    def test_read_only_mode_allows_read(self, guard):
        """Test that read-only mode allows read actions."""
        result = guard.check_read_only("view details")
        assert result is True
        
        result = guard.check_read_only("navigate to page")
        assert result is True
        
        result = guard.check_read_only("extract data")
        assert result is True
    
    def test_audit_log(self, guard):
        """Test that actions are logged."""
        guard.check_url("https://equateplus.com/home")
        guard.check_button("View")
        
        log = guard.get_audit_log()
        
        assert "home" in log.lower()
        assert "view" in log.lower()
    
    def test_blocked_attempts_logged(self, guard):
        """Test that blocked attempts are recorded."""
        try:
            guard.check_url("https://equateplus.com/transact")
        except SafetyError:
            pass
        
        blocked = guard.get_blocked_attempts()
        assert len(blocked) == 1
        assert "transact" in blocked[0].lower()
    
    def test_context_manager(self, guard):
        """Test context manager functionality."""
        with guard as g:
            g.check_url("https://equateplus.com/home")
        
        # Should not raise


class TestSafetyConfig:
    """Test SafetyConfig defaults and customization."""
    
    def test_default_read_only(self):
        """Test that read_only is True by default."""
        config = SafetyConfig()
        assert config.read_only is True
    
    def test_default_blocked_urls(self):
        """Test that dangerous URLs are blocked by default."""
        config = SafetyConfig()
        
        assert any("transact" in url for url in config.blocked_url_patterns)
        assert any("transfer" in url for url in config.blocked_url_patterns)
        assert any("sell" in url for url in config.blocked_url_patterns)
    
    def test_default_blocked_buttons(self):
        """Test that dangerous buttons are blocked by default."""
        config = SafetyConfig()
        
        assert "Place Order" in config.blocked_button_texts
        assert "Submit" in config.blocked_button_texts
        assert "Confirm" in config.blocked_button_texts
    
    def test_custom_blocked_urls(self):
        """Test custom blocked URL patterns."""
        config = SafetyConfig(
            blocked_url_patterns=[r".*/custom_block.*"]
        )
        guard = SafetyGuard(config)
        
        with pytest.raises(SafetyError):
            guard.check_url("https://example.com/custom_block/page")
